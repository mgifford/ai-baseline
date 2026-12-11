# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a quality profile on Markdown files: spelling, Markdown structure and links.

    python3 quality/run.py --profile markdown --changed-from origin/main
    python3 quality/run.py --profile markdown README.md CONTRIBUTING.md
    python3 quality/run.py --profile markdown --print-config

Run it from the root of the repository to check. Nothing is read from that repository's
configuration except the tools' own configuration files (cspell.json, .markdownlint-cli2.jsonc,
lychee.toml); no command line comes from a file (decision D3). The run never writes to the
checked files.

Exit codes: 0 no check found a failure, 1 at least one did, 2 at least one check could not run
(a required tool is missing, a tool broke, the base reference is wrong, bad arguments). An error
outranks a failure. A check that did not run is never reported as passed. Its status is one of
"skipped" (an optional tool is not installed), "unchecked" (nothing was left to check) or "error".

Spelling and Markdown structure are required, because `npm ci` installs them. Links is optional
because Lychee is a separate program. --require NAME[,NAME] or QUALITY_REQUIRE_TOOLS=1 makes a
missing tool an error instead of a skip.
"""
import argparse
import json
import os
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

if __package__ in (None, ""):  # started as "python3 quality/run.py": put the repository root on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quality import check_links, check_markdown, check_spelling, gitdiff, jsonc, tools  # noqa: E402
from quality.tools import ToolError, ToolMissing  # noqa: E402

PROFILES = {"markdown": ("spelling", "markdown", "links")}
LABELS = {"spelling": "spelling", "markdown": "Markdown structure", "links": "links"}
REQUIRED = ("spelling", "markdown")
NOT_IN_PROFILE = ("prose style (no prose linter was chosen: the regional preference is done by CSpell, "
                  "see plan step 2.4)",)

Outcome = namedtuple("Outcome", "name status detail text")


def _run_spelling(files, cwd, added, locale, args):
    result = check_spelling.check(locale, files, cwd, added=added, preference=args.preference)
    fails = sum(1 for f in result.findings if f.kind == "misspelling")
    warns = len(result.findings) - fails
    detail = "%d failure(s), %d warning(s)" % (fails, warns)
    if result.excluded:
        detail += "; %d of %d file(s) excluded by the repository's cspell configuration" % (result.excluded, len(files))
    if check_spelling.exit_code(result):
        status = "failed"
    elif result.checked == 0:
        status, detail = "unchecked", "every file is excluded by the repository's cspell configuration"
    else:
        status = "passed"
    return Outcome("spelling", status, detail, check_spelling.render(result, locale))


def _run_markdown(files, cwd, added, locale, args):
    result = check_markdown.check(files, cwd, added=added)
    status = "failed" if check_markdown.exit_code(result) else "passed"
    return Outcome("markdown", status, "%d finding(s)" % len(result.findings), check_markdown.render(result))


def _run_links(files, cwd, added, locale, args):
    result = check_links.check(files, cwd, added=added, offline=args.offline)
    text = check_links.render(result)
    fails = sum(1 for f in result.findings if f.severity == "fail")
    detail = "%d failure(s), %d report(s), %d skipped, not checked" % (
        fails, len(result.findings) - fails, len(result.skipped))
    if result.excluded_files:
        detail += "; %d of %d file(s) excluded by the repository's lychee configuration" % (
            len(result.excluded_files), len(files))
    if check_links.exit_code(result):
        status = "failed"
    elif result.checked_files == 0:
        status, detail = "unchecked", "every file is excluded by the repository's lychee configuration"
    else:
        status = "passed"
    return Outcome("links", status, detail, text)


RUNNERS = {"spelling": _run_spelling, "markdown": _run_markdown, "links": _run_links}


def _required(args):
    names = set(REQUIRED) | set(args.require)
    if os.environ.get("QUALITY_REQUIRE_TOOLS") == "1":
        names |= set(PROFILES[args.profile])
    return names


def run_checks(args, cwd, files, added, locale):
    required = _required(args)
    outcomes = []
    for name in PROFILES[args.profile]:
        label = LABELS[name]
        try:
            outcomes.append(RUNNERS[name](files, cwd, added, locale, args))
        except ToolMissing as error:
            if name in required:
                outcomes.append(Outcome(label, "error", str(error).rstrip("."), "ERROR: %s" % error))
            else:
                outcomes.append(Outcome(label, "skipped", str(error).rstrip("."), "skipped: %s" % error))
        except ToolError as error:
            outcomes.append(Outcome(label, "error", str(error), "ERROR: %s" % error))
    return [o._replace(name=LABELS.get(o.name, o.name)) for o in outcomes]  # runners name a check by its key


def exit_code(outcomes):
    if any(o.status == "error" for o in outcomes):
        return 2
    return 1 if any(o.status == "failed" for o in outcomes) else 0


def render(outcomes, profile, file_count, locale):
    lines = ["Profile %s: %d Markdown file(s), locale %s" % (profile, file_count, locale), ""]
    for o in outcomes:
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
        if name not in LABELS:
            raise argparse.ArgumentTypeError("%r is not a check; choose from %s" % (name, ", ".join(LABELS)))
    return names


def main(argv=None, cwd=None):
    parser = argparse.ArgumentParser(prog="python3 quality/run.py", description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="*", help="Markdown files to check, relative to the repository root")
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("--changed-from", metavar="BASE", help="check Markdown files changed since this reference")
    parser.add_argument("--locale", choices=check_spelling.LOCALES,
                        help="default is the language in cspell.json, else en-US")
    parser.add_argument("--preference", choices=("added", "all", "off"), default="added")
    parser.add_argument("--offline", action="store_true", help="links: check local targets only, skip web links")
    parser.add_argument("--require", type=_require_names, default=[], metavar="NAME[,NAME]",
                        help="treat a missing tool for these checks as an error (%s)" % ", ".join(LABELS))
    parser.add_argument("--print-config", action="store_true",
                        help="print the tools, versions, locale and files this run would use, and stop")
    args = parser.parse_args(argv)
    cwd = str(cwd or os.getcwd())
    try:
        if args.print_config:
            print(describe(args, cwd))
            return 0
        locale, _ = locale_with_source(args, cwd)
        added = None
        files = list(args.paths)
        if args.changed_from:
            added = gitdiff.changes(args.changed_from, cwd)
            files = sorted(set(files) | set(added)) if files else sorted(added)
        elif not files:
            parser.error("name files to check, or give --changed-from BASE")
    except (ToolError, gitdiff.GitError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    if not files:
        print("Profile %s: no Markdown files changed since %s, so nothing was checked." % (args.profile, args.changed_from))
        outcomes = [Outcome(LABELS[n], "unchecked", "no Markdown files changed", "") for n in PROFILES[args.profile]]
        print("\n".join("%s: %s (%s)" % (o.name, o.status, o.detail) for o in outcomes))
        print("exit code 0")
        return 0
    outcomes = run_checks(args, cwd, files, added, locale)
    print(render(outcomes, args.profile, len(files), locale))
    return exit_code(outcomes)


if __name__ == "__main__":
    sys.exit(main())
