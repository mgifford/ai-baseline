# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a quality profile on Markdown files: spelling, Markdown structure and links.

    python3 quality/run.py --profile markdown --changed-from origin/main
    python3 quality/run.py --profile markdown README.md CONTRIBUTING.md
    python3 quality/run.py --profile markdown --plan plan.json --report report.json --summary summary.md
    python3 quality/run.py --profile markdown --print-config

Run it from the root of the repository to check. Nothing is read from that repository's
configuration except the tools' own configuration files (cspell.json, .markdownlint-cli2.jsonc,
lychee.toml); no command line comes from a file (decision D3). The run never writes to the
checked files.

--plan reads the plan that quality/detect_changes.py writes: which files each check reads,
which links are checked for local targets only, and the added lines. --report writes the JSON
report and --summary appends the Markdown summary (quality/report.py).

Exit codes: 0 no check found a failure, 1 at least one did, 2 at least one check could not run
(a required tool is missing, a tool broke, the base reference or plan is wrong, bad arguments).
An error outranks a failure. A check that did not run is never reported as passed. Statuses:
"passed", "warning" (warnings only), "unverified" (something it tried got no verdict), "failed",
"error", "unchecked" (nothing was left to check) and "skipped" (not selected, not in the profile,
or an optional tool is not installed).

Spelling and Markdown structure are required, because `npm ci` installs them. Links is optional
because Lychee is a separate program. --require NAME[,NAME] or QUALITY_REQUIRE_TOOLS=1 makes a
missing tool an error instead of a skip.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):  # started as "python3 quality/run.py": put the repository root on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quality import check_links, check_markdown, check_spelling, gitdiff, impact, jsonc, report, tools  # noqa: E402
from quality.tools import ToolError, ToolMissing  # noqa: E402

PROFILES = impact.PROFILES
LABELS = {"spelling": "spelling", "markdown": "Markdown structure", "links": "links",
          "mermaid": "Mermaid diagrams", "accessibility": "rendered accessibility"}
REQUIRED = ("spelling", "markdown")
NOT_IN_PROFILE = ("prose style (no prose linter was chosen: the regional preference is done by CSpell, "
                  "see plan step 2.4)",)

Outcome = namedtuple("Outcome", "name status detail text data")


class PlanError(Exception):
    """The plan file cannot be used. Exit 2."""


def _run_spelling(files, cwd, added, locale, args, local_only=()):
    result = check_spelling.check(locale, files, cwd, added=added, preference=args.preference)
    fails = sum(1 for f in result.findings if f.kind == "misspelling")
    warns = len(result.findings) - fails
    detail = "%d failure(s), %d warning(s)" % (fails, warns)
    if result.excluded:
        detail += "; %d of %d file(s) excluded by the repository's cspell configuration" % (result.excluded, len(files))
    status = report.status_for(fails, 0, warns, result.checked)
    if status == "unchecked":
        detail = "every file is excluded by the repository's cspell configuration"
    data = {"files": result.checked, "failures": fails, "warnings": warns, "unverified": 0,
            "excludedFiles": result.excluded, "findings": report.spelling_findings(result)}
    return Outcome("spelling", status, detail, check_spelling.render(result, locale), data)


def _run_markdown(files, cwd, added, locale, args, local_only=()):
    result = check_markdown.check(files, cwd, added=added)
    status = report.status_for(len(result.findings), 0, 0, result.linted)
    data = {"files": result.linted, "failures": len(result.findings), "warnings": 0, "unverified": 0,
            "findings": report.markdown_findings(result)}
    return Outcome("markdown", status, "%d finding(s)" % len(result.findings), check_markdown.render(result), data)


def _run_links(files, cwd, added, locale, args, local_only=()):
    online = check_links.check(files, cwd, added=added, offline=args.offline) if files else None
    local = check_links.check(local_only, cwd, added=added, offline=True) if local_only else None
    parts = [r for r in (online, local) if r is not None]
    text = check_links.render(online) if online else ""
    if local:
        text += ("\n\n" if text else "") + "Local targets only, in %d file(s) that did not change:\n%s" % (
            len(local_only), check_links.render(local))
    findings = [f for r in parts for f in report.link_findings(r)]
    fails = sum(1 for f in findings if f["severity"] == "fail")
    unverified = sum(1 for f in findings if f["severity"] == "unverified")
    warns = len(findings) - fails - unverified
    skipped = sum(len(r.skipped) for r in parts)
    excluded = [name for r in parts for name in r.excluded_files]
    checked = sum(r.checked_files for r in parts)
    detail = "%d failure(s), %d unverified, %d warning(s), %d skipped, not checked" % (fails, unverified, warns, skipped)
    if excluded:
        detail += "; %d of %d file(s) excluded by the repository's lychee configuration" % (
            len(excluded), len(files) + len(local_only))
    status = report.status_for(fails, unverified, warns, checked)
    if status == "unchecked":
        detail = "every file is excluded by the repository's lychee configuration"
    data = {"files": online.checked_files if online else 0, "localOnlyFiles": local.checked_files if local else 0,
            "failures": fails, "warnings": warns, "unverified": unverified, "skippedItems": skipped,
            "fromCache": sum(r.cached for r in parts), "excludedFiles": len(excluded),
            "externalLinks": bool(online) and not args.offline, "findings": findings}
    return Outcome("links", status, detail, text, data)


RUNNERS = {"spelling": _run_spelling, "markdown": _run_markdown, "links": _run_links}


def _required(args):
    names = set(REQUIRED) | set(args.require)
    if os.environ.get("QUALITY_REQUIRE_TOOLS") == "1":
        names |= set(PROFILES[args.profile])
    return names


def _not_run(name, status, reason):
    return Outcome(LABELS[name], status, reason, "", {"id": name, "status": status, "reason": reason})


def run_checks(args, cwd, selection, added, locale):
    """Run the checks of the profile. selection maps a check name to {"files", "localOnlyFiles", "reasons"},
    or to {"skipped": reason} for a check the plan leaves out. Checks outside the profile are listed as skipped."""
    required = _required(args)
    outcomes = []
    for name in PROFILES[args.profile] + impact.NOT_IN_PROFILE[args.profile]:
        label = LABELS[name]
        entry = selection.get(name) or {"skipped": "not part of profile %s" % args.profile}
        if "skipped" in entry:
            outcomes.append(_not_run(name, "skipped", entry["skipped"]))
            continue
        files, local_only = list(entry["files"]), list(entry.get("localOnlyFiles", []))
        if not files and not local_only:
            outcomes.append(_not_run(name, "unchecked", "; ".join(entry["reasons"])))
            continue
        started = time.monotonic()
        try:
            outcome = RUNNERS[name](files, cwd, added, locale, args, local_only)._replace(name=label)
        except ToolMissing as error:
            status = "error" if name in required else "skipped"
            outcome = Outcome(label, status, str(error).rstrip("."), ("ERROR: %s" if status == "error" else "skipped: %s") % error,
                              {"reason": str(error)})
        except ToolError as error:
            outcome = Outcome(label, "error", str(error), "ERROR: %s" % error, {"reason": str(error)})
        outcome.data.update(id=name, status=outcome.status, seconds=round(time.monotonic() - started, 1))
        outcomes.append(outcome)
    return outcomes


def exit_code(outcomes):
    return report.exit_code([o.status for o in outcomes])


def render(outcomes, header):
    lines = [header, ""]
    for o in outcomes:
        if o.text:
            lines += ["== %s ==" % o.name, o.text, ""]
    lines.append("== summary ==")
    for o in outcomes:
        lines.append("%s: %s (%s)" % (o.name, o.status, o.detail))
    lines.append("exit code %d" % exit_code(outcomes))
    return "\n".join(lines)


def _package_version(name):
    """Version of a Node package that npm ci installed, or None."""
    path = tools.ROOT / "node_modules" / name / "package.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


def _command_line(command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (done.stdout or done.stderr).strip().splitlines()
    return lines[0].strip() if done.returncode == 0 and lines else None


def locale_with_source(args, cwd):
    if args.locale:
        return args.locale, "from --locale"
    declared = check_spelling.declared_locale(cwd)
    if declared:
        return declared, "from the repository's cspell file"
    return "en-US", "default"


def _preference_line(args, locale):
    if args.preference == "off":
        return "off"
    if locale not in check_spelling.PREFERENCE_LOCALES:
        return "not applicable for %s" % locale
    return "warns on %s (%s)" % ("added lines" if args.preference == "added" else "every line", locale)


def _relative_to_root(path):
    try:
        return str(Path(path).resolve().relative_to(tools.ROOT))
    except ValueError:
        return str(path)


def _word_lists(cwd):
    base = jsonc.load(str(tools.CONFIG / "cspell" / "base.json"))
    available = [d["name"] for d in base.get("dictionaryDefinitions", [])]
    enabled = []
    own = check_spelling.repo_config(cwd)
    if own:
        try:
            enabled = [n for n in jsonc.load(own).get("dictionaries", []) if n in available]
        except (OSError, ValueError):
            enabled = []
    return available, enabled


def describe(args, cwd):
    """The configuration this run would use, as text. Runs no check."""
    locale, source = locale_with_source(args, cwd)
    required = _required(args)
    names = PROFILES[args.profile]
    lines = [
        "profile: %s" % args.profile,
        "checks: %s" % ", ".join("%s (%s)" % (LABELS[n], "required" if n in required else "optional") for n in names),
        "repository: %s" % cwd,
        "quality tools from: %s" % tools.ROOT,
        "python: %s" % ".".join(str(n) for n in sys.version_info[:3]),
    ]
    node = _command_line(["node", "--version"])
    lines.append("node: %s" % (node or "not found (needed by cspell and markdownlint-cli2; run npm ci after installing Node)"))
    for label, package, tool in (("cspell", "cspell", "cspell"), ("@cspell/dict-en-ca", "@cspell/dict-en-ca", "cspell"),
                                 ("markdownlint-cli2", "markdownlint-cli2", "markdownlint-cli2")):
        version = _package_version(package) if tools.node_tool(tool) else None
        lines.append("%s: %s" % (label, version) if version else
                     "%s: not installed (required; run npm ci)" % label)
    exe = tools.path_tool("lychee")
    version = _command_line([exe, "--version"]) if exe else None
    lines.append("lychee: %s" % version if version else
                 "lychee: not installed (%s)" % ("required" if "links" in required else "optional"))
    lines += ["", "locale: %s (%s)" % (locale, source),
              "regional preference: %s" % _preference_line(args, locale), "", "configuration files:"]
    cspell = [_relative_to_root(check_spelling.locale_config(locale)) + " (shared)"]
    own = check_spelling.repo_config(cwd)
    if own:
        cspell.append(os.path.relpath(own, cwd) + " (this repository's own)")
    if args.preference != "off" and locale in check_spelling.PREFERENCE_LOCALES:
        cspell.append(_relative_to_root(check_spelling.locale_config(locale, preference=True))
                      + " (shared, regional preference pass)")
    lines.append("  cspell: %s" % ", ".join(cspell))
    own = next((n for n in check_markdown.REPO_CONFIGS if os.path.exists(os.path.join(cwd, n))), None)
    lines.append("  markdownlint: %s" % ("%s (this repository's own)" % own if own else
                 "%s (shared baseline; this repository has none)" % _relative_to_root(check_markdown.BASELINE)))
    own = check_links.repo_config(cwd)
    lines.append("  lychee: %s" % ("%s (this repository's own)" % os.path.relpath(own, cwd) if own else
                 "%s (shared; this repository has none)" % _relative_to_root(check_links.SHARED_CONFIG)))
    available, enabled = _word_lists(cwd)
    lines += ["", "word lists available: %s" % ", ".join(available),
              "word lists enabled by this repository: %s" % (", ".join(enabled) or "none")]
    lines += ["", "not in this profile: %s" % NOT_IN_PROFILE[0]]
    return "\n".join(lines)


def _require_names(text):
    names = [n.strip() for n in text.split(",") if n.strip()]
    for name in names:
        if name not in RUNNERS:
            raise argparse.ArgumentTypeError("%r is not a check; choose from %s" % (name, ", ".join(RUNNERS)))
    return names


def read_plan(path, profile):
    """The plan written by quality/detect_changes.py. Raises PlanError when it cannot be used."""
    try:
        with open(path, encoding="utf-8") as handle:
            plan = json.load(handle)
    except (OSError, ValueError) as error:
        raise PlanError("the plan %s cannot be read: %s" % (path, error))
    if not isinstance(plan, dict) or plan.get("schemaVersion") != 1:
        raise PlanError("the plan %s has schemaVersion %r; this run reads 1" % (path, plan.get("schemaVersion")
                                                                                if isinstance(plan, dict) else None))
    if plan.get("profile") != profile:
        raise PlanError("the plan is for profile %r, not %r" % (plan.get("profile"), profile))
    try:
        selection = {c["id"]: {"files": list(c["files"]), "localOnlyFiles": list(c.get("localOnlyFiles", [])),
                               "reasons": list(c["reasons"])} for c in plan["checks"]}
        for item in plan["skipped"]:
            selection.setdefault(item["id"], {"skipped": item["reason"]})
        added = None
        if plan["scope"] == "changed":
            added = {path: {n for start, end in ranges for n in range(start, end + 1)}
                     for path, ranges in plan["addedLines"].items()}
    except (KeyError, TypeError, ValueError) as error:
        raise PlanError("the plan is missing or garbles a field: %s" % error)
    return plan, selection, added


def _git_line(args, cwd):
    try:
        done = subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def tool_versions():
    exe = tools.path_tool("lychee")
    return {
        "python": ".".join(str(n) for n in sys.version_info[:3]),
        "node": _command_line(["node", "--version"]),
        "cspell": _package_version("cspell"),
        "@cspell/dict-en-ca": _package_version("@cspell/dict-en-ca"),
        "markdownlint-cli2": _package_version("markdownlint-cli2"),
        "lychee": _command_line([exe, "--version"]) if exe else None,
    }


def limitations(scope_type, outcomes, offline, not_evaluated):
    ran = {o.data["id"] for o in outcomes if o.status not in ("skipped", "unchecked", "error")}
    items = []
    if scope_type == "changed":
        items.append("Markdown files that did not change were checked only where a configuration change or a "
                     "removed file required it.")
        if "links" in ran:
            items.append("Links in files that did not change were checked for local targets only.")
    elif scope_type == "named files":
        items.append("Only the files named on the command line were checked.")
    if offline and "links" in ran:
        items.append("External links were not requested.")
    if not_evaluated:
        items.append("%d changed file(s) are not read by any check in this profile." % not_evaluated)
    items.append("Wording, rendered pages and accessibility need a person to review: these checks read Markdown "
                 "source only.")
    return items


def write_outputs(args, cwd, outcomes, locale, source, scope, commit, started):
    """Write the JSON report and append the summary, when asked to."""
    if not (args.report or args.summary):
        return
    meta = {
        "repository": os.environ.get("GITHUB_REPOSITORY"), "commit": commit, "event": os.environ.get("GITHUB_EVENT_NAME"),
        "workflowRevision": os.environ.get("QUALITY_WORKFLOW_SHA") or None,
        "configurationRevision": _git_line(["rev-parse", "HEAD"], tools.ROOT),
        "profile": args.profile, "locale": locale, "localeSource": source, "startedAt": started,
        "finishedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tools": tool_versions(),
        "scope": scope,
        "limitations": limitations(scope["type"], outcomes, args.offline, scope.get("notEvaluated", 0)),
    }
    document = report.build([o.data for o in outcomes], meta)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as handle:
            handle.write(report.summary(document) + "\n")


def main(argv=None, cwd=None):
    parser = argparse.ArgumentParser(prog="python3 quality/run.py", description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="*", help="Markdown files to check, relative to the repository root")
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("--changed-from", metavar="BASE", help="check Markdown files changed since this reference")
    parser.add_argument("--plan", metavar="FILE", help="check what this plan from quality/detect_changes.py names")
    parser.add_argument("--report", metavar="FILE", help="write the JSON report here")
    parser.add_argument("--summary", metavar="FILE", help="append the Markdown summary to this file")
    parser.add_argument("--locale", choices=check_spelling.LOCALES,
                        help="default is the language in cspell.json, else en-US")
    parser.add_argument("--preference", choices=("added", "all", "off"), default="added")
    parser.add_argument("--offline", action="store_true", help="links: check local targets only, skip web links")
    parser.add_argument("--require", type=_require_names, default=[], metavar="NAME[,NAME]",
                        help="treat a missing tool for these checks as an error (%s)" % ", ".join(RUNNERS))
    parser.add_argument("--print-config", action="store_true",
                        help="print the tools, versions, locale and files this run would use, and stop")
    args = parser.parse_args(argv)
    if args.plan and (args.changed_from or args.paths):
        parser.error("--plan names the files; do not combine it with --changed-from or file names")
    cwd = str(cwd or os.getcwd())
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    names = PROFILES[args.profile]
    try:
        if args.print_config:
            print(describe(args, cwd))
            return 0
        locale, source = locale_with_source(args, cwd)
        if args.plan:
            plan, selection, added = read_plan(args.plan, args.profile)
            files = sorted({f for entry in selection.values() for f in entry.get("files", []) + entry.get("localOnlyFiles", [])})
            header = "Profile %s: %d Markdown file(s), locale %s, %s scope" % (args.profile, len(files), locale, plan["scope"])
            scope = {"type": plan["scope"], "reason": plan["scopeReason"], "fallback": plan["fallback"],
                     "changedFiles": len(plan["changes"]), "markdownFilesChecked": len(files),
                     "notEvaluated": plan["notEvaluated"]["count"]}
            commit = plan["head"]
        else:
            added = None
            files = list(args.paths)
            if args.changed_from:
                added = gitdiff.changes(args.changed_from, cwd)
                files = sorted(set(files) | set(added)) if files else sorted(added)
            elif not files:
                parser.error("name files to check, or give --changed-from BASE")
            reason = "no Markdown files changed" if args.changed_from else "no files named"
            selection = {name: {"files": files, "reasons": [reason]} for name in names}
            header = "Profile %s: %d Markdown file(s), locale %s" % (args.profile, len(files), locale)
            if not files:
                header = "Profile %s: no Markdown files changed since %s, so nothing was checked." % (
                    args.profile, args.changed_from)
            scope = {"type": "changed" if args.changed_from else "named files",
                     "reason": ("changed since the merge base with %s, including uncommitted files" % args.changed_from
                                if args.changed_from else "files named on the command line"),
                     "fallback": False, "changedFiles": len(files), "markdownFilesChecked": len(files),
                     "notEvaluated": 0}
            commit = _git_line(["rev-parse", "HEAD"], cwd)
    except (ToolError, gitdiff.GitError, PlanError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    outcomes = run_checks(args, cwd, selection, added, locale)
    print(render(outcomes, header))
    write_outputs(args, cwd, outcomes, locale, source, scope, commit, started)
    return exit_code(outcomes)


if __name__ == "__main__":
    sys.exit(main())
