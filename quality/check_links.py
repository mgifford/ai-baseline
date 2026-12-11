# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Link checks with Lychee, and a classification of what it reports.

Lychee finds the links in Markdown files and requests them. It gives no opinion on what a
result means for a repository. This module runs it with the shared configuration, reads its JSON
report, and sorts each problem into a class that says what to do and what the check could not
establish. Brief 9 of the plan sets the rules: a missing local file or anchor and an address that
cannot be parsed are failures, because the repository owns them; everything about other people's
servers is a report, because a single request cannot prove a page is gone.

Lychee behaviour used here, observed with Lychee 0.24.2 (see quality/fixtures/links/samples/):
- `--format json` writes the report to standard output. Exit 0 is clean, 2 is "link failures",
  1 is missing input or an unexpected error, 3 is a bad configuration file.
- `-v` is needed for a complete report: without it success_map and (it seems) redirect_map are empty.
- `--include-fragments anchor-only` makes it check "#heading" anchors in local Markdown. The default
  does not, and a missing anchor passes silently. The shared configuration turns it on.
- `--offline` blocks requests. Every web, mail and phone link is then listed in excluded_map as
  "Excluded", so offline runs give "skipped, not checked" counts and never a verdict on those links.
- `exclude_path` in the configuration silently drops a named input, and the report then shows zero
  links. `--dump-inputs` lists the inputs that survive, so a file that was dropped is named here.
- Each entry in error_map, timeout_map, redirect_map and excluded_map has a url, a status with a
  text and sometimes a code, a span with line and column, and for redirects a chain.
- An address that cannot be parsed has the url "error:" and the address inside the status text.

Not verified: how Lychee words and codes an HTTP 404, 410, 401, 403, 429 or 5xx, because no run
that could observe one was possible where this was written. The classification of those rests on
the status code field, whose use for rejected statuses is an assumption; see the README in
quality/fixtures/links/samples/. The local-server test in quality/tests/test_links.py checks it
where the machine allows a local server.

Exit codes: 0 no failure (reports and skipped links do not fail), 1 a failure, 2 a tool error.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import namedtuple
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

from quality import gitdiff, tools
from quality.tools import ToolError, ToolMissing

SHARED_CONFIG = tools.CONFIG / "lychee" / "lychee.toml"
REPO_CONFIG = "lychee.toml"
INSTALL_HINT = "Install it from https://lychee.cli.rs/guides/getting-started/ (version 0.24 or later)."
REQUIRED = ("total", "successful", "errors", "excludes", "error_map", "timeout_map", "redirect_map", "excluded_map")

# class -> (severity, suggested action, what this check could not establish)
CLASSES = {
    "broken-internal-target": (
        "fail", "Fix the path, or add the missing file or image.",
        "Checked against the files on disk in this checkout. A file that exists only on another branch counts as missing."),
    "broken-internal-anchor": (
        "fail", "Fix the anchor, or the heading it points to.",
        "Anchors were matched with Lychee's own rules for turning headings into anchors, which can differ from "
        "the rules of the site that renders the page. Confirm in the rendered page before changing a heading."),
    "invalid-url": (
        "fail", "Correct the address so that it can be parsed.",
        "The address was not requested because it could not be read as a URL."),
    "not-found": (
        "report", "Confirm in a browser. If the page is gone, replace the link or cite an archived copy.",
        "A 404 or 410 can be temporary, can be sent only to automated requests, or can follow a move. "
        "This does not prove the page is gone."),
    "restricted": (
        "report", "Open the link in a browser. If it works for people, leave it.",
        "A 401 or 403 means the server refused this check, often because it needs a sign-in or blocks "
        "automated requests. The link was not verified."),
    "rate-limited": (
        "report", "Run the check again later. Do not retry in a loop.",
        "A 429 means the server asked this check to slow down. The link was not verified."),
    "unavailable": (
        "report", "Run the check again later. If it keeps failing, confirm in a browser.",
        "A 5xx status usually means the server had a temporary problem. The link was not verified."),
    "timeout": (
        "report", "Run the check again. If it keeps timing out, confirm in a browser.",
        "There was no answer within the time allowed. The page may be slow or may block automated requests. "
        "The link was not verified."),
    "network-error": (
        "report", "Run the check again from a network that reaches the site, then confirm in a browser.",
        "The request failed before any HTTP status arrived (name lookup, connection, TLS or a proxy). "
        "The link was not verified."),
    "http-error": (
        "report", "Confirm in a browser.",
        "The server answered with a status that this check does not sort. The link was not verified."),
    "redirect": (
        "report", "Update the link to the address it redirects to.",
        "The link works. A permanent redirect can disappear later, so the final address is the safer one."),
    "redirect-temporary": (
        "report", "Confirm that the temporary redirect is intended before changing the link.",
        "The link works through a temporary redirect (302, 303 or 307), which may be deliberate."),
    "unclassified": (
        "report", "Confirm in a browser, and report the status to the maintainers of this check.",
        "Lychee reported a status that this check does not recognise. The link was not verified."),
}
TEMPORARY = (302, 303, 307)

Finding = namedtuple("Finding", "source line column target status code classification severity from_cache "
                                "redirect_to line_changed")
Skipped = namedtuple("Skipped", "source line target")
Result = namedtuple("Result", "findings skipped found verified cached unsupported unknown checked_files "
                              "excluded_files offline checked_at")


def repo_config(cwd):
    path = os.path.join(str(cwd), REPO_CONFIG)
    return path if os.path.exists(path) else None


def _entries(report, name):
    """(source, entry) pairs of one result map, in the order Lychee wrote them."""
    value = report.get(name)
    if not isinstance(value, dict):
        raise ToolError("lychee's report has no usable %r; its format may have changed" % name)
    for source, entries in value.items():
        for entry in entries:
            yield source, entry


def _display(url, root):
    """A file URL inside the repository as a path relative to it. Anything else is unchanged."""
    if not url.startswith("file://"):
        return url
    parts = urlsplit(url)
    path = unquote(parts.path)
    base = os.path.realpath(root)
    try:
        relative = os.path.relpath(path, base)
    except ValueError:
        return url
    if relative.startswith(".."):
        return url
    return relative + ("#" + parts.fragment if parts.fragment else "")


def _status_code(status):
    code = status.get("code")
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _classify(kind, entry):
    """Class of one error, timeout or redirect entry."""
    status = entry.get("status") or {}
    text = str(status.get("text", ""))
    lowered = text.lower()
    code = _status_code(status)
    if kind == "timeout":
        return "timeout"
    if kind == "redirect":
        hops = (entry.get("redirects") or {}).get("redirects") or []
        return "redirect-temporary" if any(h.get("code") in TEMPORARY for h in hops) else "redirect"
    if code is not None:
        if code in (404, 410):
            return "not-found"
        if code in (401, 403):
            return "restricted"
        if code == 429:
            return "rate-limited"
        if 500 <= code <= 599:
            return "unavailable"
        return "http-error"
    if lowered.startswith("error building url") or entry.get("url") == "error:":
        return "invalid-url"
    if "cannot find fragment" in lowered:
        return "broken-internal-anchor"
    if "file not found" in lowered or str(entry.get("url", "")).startswith("file:"):
        return "broken-internal-target"
    if "timed out" in lowered or "timeout" in lowered:
        return "timeout"
    if lowered.startswith("network error"):
        return "network-error"
    return "unclassified"


def parse(report, root, checked_at, offline=False, added=None):
    """Turn Lychee's JSON report (already loaded) into a Result.

    root is the repository directory, used to show local targets as relative paths.
    added maps each path to the set of its added lines, only to say whether a finding is on one.
    Raises ToolError if the report is missing a part, or counts more problems than it lists:
    either means the format changed, and a changed format must not pass as clean.
    """
    for key in REQUIRED:
        if key not in report:
            raise ToolError("lychee's report has no %r; its format may have changed" % key)
    findings, skipped = [], []
    listed = {"error": 0, "timeout": 0, "redirect": 0}
    for kind, name in (("error", "error_map"), ("timeout", "timeout_map"), ("redirect", "redirect_map")):
        for source, entry in _entries(report, name):
            listed[kind] += 1
            classification = _classify(kind, entry)
            status = entry.get("status") or {}
            text = str(status.get("text", ""))
            target = str(entry.get("url", ""))
            if classification == "invalid-url":
                match = re.search(r'Error building URL for "([^"]*)"', text)
                target = match.group(1) if match else target
            hops = (entry.get("redirects") or {}).get("redirects") or []
            span = entry.get("span") or {}
            line = int(span.get("line", 0))
            findings.append(Finding(
                source, line, int(span.get("column", 0)), _display(target, root), text, _status_code(status),
                classification, CLASSES[classification][0], "cached" in text.lower(),
                hops[-1].get("url") if hops else None,
                None if added is None else line in added.get(source, ())))
    for source, entry in _entries(report, "excluded_map"):
        span = entry.get("span") or {}
        skipped.append(Skipped(source, int(span.get("line", 0)), str(entry.get("url", ""))))
    if report["errors"] > listed["error"] + listed["timeout"]:
        raise ToolError("lychee counted %d errors but listed %d; its report format may have changed"
                        % (report["errors"], listed["error"] + listed["timeout"]))
    if report["excludes"] > len(skipped):
        raise ToolError("lychee counted %d excludes but listed %d; its report format may have changed"
                        % (report["excludes"], len(skipped)))
    findings.sort(key=lambda f: (f.source, f.line, f.column, f.classification))
    return Result(findings, skipped, report["total"], report["successful"], report.get("cached", 0),
                  report.get("unsupported", 0), report.get("unknown", 0), 0, (), offline, checked_at)


def _tail(done):
    return (done.stderr or done.stdout or "").strip()[-400:]


def check(files, cwd, added=None, config=None, offline=False, extra_args=(), exe=None, now=None):
    """Run Lychee on the files and classify what it reports.

    config is the Lychee configuration file. By default it is lychee.toml in cwd if there is one,
    else the shared one. extra_args are passed to Lychee after the standard ones; the tests use it
    to shorten timeouts, and no file or setting in a repository can supply it.
    """
    files = list(files)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not files:
        return Result([], [], 0, 0, 0, 0, 0, 0, (), offline, stamp)
    exe = exe or tools.path_tool("lychee")
    if exe is None:
        raise ToolMissing("lychee is not installed. " + INSTALL_HINT)
    for name in files:
        if not os.path.isfile(os.path.join(str(cwd), name)):
            raise ToolError("not a file: %s" % name)
    config = str(config or repo_config(cwd) or SHARED_CONFIG)
    # Which of the named files does the configuration leave in? A dropped file has zero links,
    # which looks the same as a file with none, so ask Lychee rather than infer.
    listing = subprocess.run([exe, "--config", config, "--dump-inputs", "--"] + files, cwd=str(cwd),
                             capture_output=True, text=True, timeout=120)
    if listing.returncode != 0:
        raise ToolError("lychee exited %d while listing its inputs: %s" % (listing.returncode, _tail(listing)))
    kept = {os.path.normpath(line.strip()) for line in listing.stdout.splitlines() if line.strip()}
    kept |= {os.path.relpath(path, str(cwd)) for path in kept if os.path.isabs(path)}
    run = [name for name in files if os.path.normpath(name) in kept]
    excluded = tuple(name for name in files if os.path.normpath(name) not in kept)
    if not run:
        return Result([], [], 0, 0, 0, 0, 0, 0, excluded, offline, stamp)
    command = [exe, "--config", config, "--no-progress", "--format", "json", "-v"]
    command += ["--offline", "--cache=false"] if offline else []  # nothing to cache, so write no cache file
    command += list(extra_args) + ["--"] + run
    try:
        done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        raise ToolError("lychee did not finish within 30 minutes")
    if done.returncode not in (0, 2):
        raise ToolError("lychee exited %d: %s" % (done.returncode, _tail(done)))
    try:
        report = json.loads(done.stdout)
    except ValueError:
        raise ToolError("lychee did not write a JSON report (is it version 0.24 or later?): %s" % _tail(done))
    result = parse(report, str(cwd), stamp, offline=offline, added=added)
    if done.returncode == 2 and report["errors"] == 0 and report.get("timeouts", 0) == 0:
        raise ToolError("lychee exited 2 but reported no failure we could read: %s" % _tail(done))
    if done.returncode == 0 and report["errors"] > 0:
        raise ToolError("lychee exited 0 but its report counts %d errors" % report["errors"])
    return result._replace(checked_files=len(run), excluded_files=excluded)


def skipped_by_scheme(result):
    """How many links were skipped, by URL scheme."""
    counts = {}
    for item in result.skipped:
        scheme = urlsplit(item.target).scheme or "unknown"
        counts[scheme] = counts.get(scheme, 0) + 1
    return counts


def exit_code(result):
    return 1 if any(f.severity == "fail" for f in result.findings) else 0


def finding_dict(finding, checked_at):
    severity, action, limitation = CLASSES[finding.classification]
    return {
        "source": finding.source, "line": finding.line, "column": finding.column, "target": finding.target,
        "status": finding.status, "code": finding.code, "checked_at": checked_at,
        "classification": finding.classification, "severity": finding.severity,
        "from_cache": finding.from_cache, "suggested_action": action, "limitations": limitation,
        "redirect_to": finding.redirect_to, "line_changed": finding.line_changed,
    }


def _summary(result):
    fails = sum(1 for f in result.findings if f.severity == "fail")
    schemes = skipped_by_scheme(result)
    detail = " (%s)" % ", ".join("%s %d" % (name, schemes[name]) for name in sorted(schemes)) if schemes else ""
    text = ("links: %d found in %d file(s) checked; %d verified; %d failure(s), %d report(s); "
            "%d skipped, not checked%s; offline: %s; from cache: %d; checked at %s"
            % (result.found, result.checked_files, result.verified, fails, len(result.findings) - fails,
               len(result.skipped), detail, "yes" if result.offline else "no", result.cached, result.checked_at))
    if result.unsupported or result.unknown:
        text += "; not classified by Lychee: %d unsupported, %d unknown" % (result.unsupported, result.unknown)
    return text


def render(result):
    lines = []
    for f in result.findings:
        shown = ("[%d]" % f.code) if f.code else "[%s]" % (f.status[:80] + ("..." if len(f.status) > 80 else ""))
        where = "" if f.line_changed is None else (" [line changed]" if f.line_changed else " [line not changed]")
        cached = " (from cache)" if f.from_cache else ""
        redirect = " -> %s" % f.redirect_to if f.redirect_to else ""
        lines.append("%-6s  %s:%d:%d  %s  %s%s %s%s%s" % (f.severity.upper(), f.source, f.line, f.column,
                                                        f.classification, f.target, redirect, shown, cached, where))
    present = sorted({f.classification for f in result.findings}, key=lambda c: (CLASSES[c][0] != "fail", c))
    if present:
        lines.append("")
        lines.append("Notes:")
        for name in present:
            lines.append("  %s: %s Limit: %s" % (name, CLASSES[name][1], CLASSES[name][2]))
        lines.append("")
    if result.excluded_files:
        shown = result.excluded_files[:5]
        more = len(result.excluded_files) - len(shown)
        lines.append("note: %d file(s) excluded by the repository's lychee configuration: %s%s"
                     % (len(result.excluded_files), ", ".join(shown), " and %d more" % more if more else ""))
    lines.append(_summary(result))
    return "\n".join(lines)


def render_json(result):
    document = {
        "checked_at": result.checked_at,
        "offline": result.offline,
        "summary": {"found": result.found, "verified": result.verified, "cached": result.cached,
                    "files_checked": result.checked_files, "unsupported": result.unsupported,
                    "unknown": result.unknown,
                    "failures": sum(1 for f in result.findings if f.severity == "fail"),
                    "reports": sum(1 for f in result.findings if f.severity != "fail"),
                    "skipped": len(result.skipped), "skipped_by_scheme": skipped_by_scheme(result)},
        "findings": [finding_dict(f, result.checked_at) for f in result.findings],
        "skipped": [s._asdict() for s in result.skipped],
        "excluded_files": list(result.excluded_files),
    }
    return json.dumps(document, indent=2)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m quality.check_links", description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="*", help="Markdown files to check, relative to the working directory")
    parser.add_argument("--changed-from", metavar="BASE", help="check files changed since this reference")
    parser.add_argument("--offline", action="store_true", help="check local links only; web links are skipped")
    parser.add_argument("--config", help="a Lychee configuration file; default is lychee.toml, else the shared one")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    cwd = os.getcwd()
    try:
        added = None
        files = list(args.paths)
        if args.changed_from:
            added = gitdiff.changes(args.changed_from, cwd)
            files = sorted(set(files) | set(added)) if files else sorted(added)
        elif not files:
            parser.error("name files to check, or give --changed-from BASE")
        result = check(files, cwd, added=added, config=args.config, offline=args.offline)
    except (ToolError, gitdiff.GitError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    print(render_json(result) if args.format == "json" else render(result))
    return exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
