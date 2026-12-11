# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spelling checks with CSpell: validity fails, regional preference only warns.

Validity: a misspelling in a checked file is a failure (decision D6).
Preference: an American spelling on a line added since the base is a warning in an en-CA
repository. It never changes the exit code. Code, quotations, identifiers and links are
exempt through the patterns in quality/config/cspell/prefer-en-CA.json.
The two are separate CSpell runs because the en-CA dictionary accepts both spellings
(a fact tested in quality/tests/test_spelling.py), so the preference cannot come from it.

CSpell behaviour used here: https://cspell.org/docs/Configuration/ and the "lint" help of the
pinned version. Its JSON reporter is @cspell/cspell-json-reporter.

Exit codes: 0 pass or warnings only, 1 a failure was found, 2 configuration or tool error.
"""
import argparse
import json
import os
import subprocess
import sys
from collections import namedtuple
from urllib.parse import unquote

from quality import gitdiff, jsonc, tools
from quality.tools import ToolError, ToolMissing

LOCALES = ("en-CA", "en-US", "en-GB")
PREFERENCE_LOCALES = ("en-CA",)
REPO_CONFIGS = ("cspell.json", ".cspell.json")

Report = namedtuple("Report", "issues checked")
Finding = namedtuple("Finding", "path row col word kind line_changed")
Result = namedtuple("Result", "findings checked excluded preference")


def locale_config(locale, preference=False):
    name = ("prefer-%s.json" if preference else "%s.json") % locale
    return tools.CONFIG / "cspell" / name


def repo_config(cwd):
    """The repository's own CSpell configuration, if it has one in its root."""
    for name in REPO_CONFIGS:
        path = os.path.join(str(cwd), name)
        if os.path.exists(path):
            return path
    return None


def declared_locale(cwd):
    """The `language` the repository's own cspell.json declares, if it is one we support."""
    path = repo_config(cwd)
    if path:
        try:
            language = jsonc.load(path).get("language")
        except (OSError, ValueError):
            return None
        if language in LOCALES:
            return language
    return None


def run_cspell(configs, files, cwd):
    """Run cspell over files with exactly these configurations. Returns a Report.

    cspell exits 1 for findings and also for a missing configuration or file, so the exit code
    is not enough. The JSON report is required and must show no errors. "checked" is the
    number of files cspell actually read: a file the repository's ignorePaths excludes is
    silently not read, and the caller decides how to report that.
    """
    exe = tools.node_tool("cspell")
    if exe is None:
        raise ToolMissing("cspell is not installed. Run: npm ci")
    if not files:
        return Report([], 0)
    command = [exe, "lint", "--no-progress", "--no-summary", "--no-config-search", "--no-must-find-files",
               "--reporter", "@cspell/cspell-json-reporter"]
    for config in configs:
        command += ["--config", str(config)]
    command += [os.path.relpath(f, str(cwd)) if os.path.isabs(f) else f for f in files]
    done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=300)
    if done.returncode not in (0, 1):
        raise ToolError("cspell exited %d: %s" % (done.returncode, done.stderr.strip()[:400]))
    try:
        report = json.loads(done.stdout)
        result = report["result"]
    except (ValueError, KeyError):
        raise ToolError("cspell gave no report: %s %s" % (done.stdout.strip()[:300], done.stderr.strip()[:300]))
    if result.get("errors"):
        raise ToolError("cspell reported %s errors: %s" % (result["errors"], json.dumps(report.get("error"))[:300]))
    if done.returncode == 1 and not report["issues"]:
        raise ToolError("cspell exited 1 with no findings and no error: %s" % done.stderr.strip()[:300])
    base = os.path.realpath(str(cwd))
    issues = []
    for item in report["issues"]:
        path = os.path.realpath(unquote(item["uri"][len("file://"):]))
        issues.append({"file": os.path.relpath(path, base), "row": item["row"], "col": item["col"],
                       "text": item["text"], "flagged": bool(item.get("isFlagged"))})
    return Report(issues, result.get("files", 0))


def check(locale, files, cwd, added=None, preference="added"):
    """Run the validity pass and, where it applies, the preference pass.

    added maps each path to the set of its added line numbers, or is None when there is no base.
    preference is "added" (warn on added lines only), "all" (every line) or "off".
    """
    if locale not in LOCALES:
        raise ValueError("unsupported locale %r; use one of %s" % (locale, ", ".join(LOCALES)))
    if preference not in ("added", "all", "off"):
        raise ValueError("preference must be added, all or off")
    shared = [locale_config(locale)]
    own = repo_config(cwd)
    extra = [own] if own else []
    validity = run_cspell(shared + extra, files, cwd)
    findings = []
    for issue in validity.issues:
        line_changed = None if added is None else issue["row"] in added.get(issue["file"], ())
        findings.append(Finding(issue["file"], issue["row"], issue["col"], issue["text"], "misspelling", line_changed))
    if preference == "off":
        status = "off"
    elif locale not in PREFERENCE_LOCALES:
        status = "not applicable: %s has no preference layer" % locale
    elif preference == "added" and added is None:
        status = "skipped: no base, so there are no added lines to judge"
    else:
        status = "checked on %s lines" % ("added" if preference == "added" else "all")
        for issue in run_cspell([locale_config(locale, preference=True)] + extra, files, cwd).issues:
            if not issue["flagged"]:
                continue
            if preference == "added" and issue["row"] not in added.get(issue["file"], ()):
                continue
            findings.append(Finding(issue["file"], issue["row"], issue["col"], issue["text"], "preference", True))
    findings.sort(key=lambda f: (f.path, f.row, f.col, f.kind))
    return Result(findings, validity.checked, len(files) - validity.checked, status)


def exit_code(result):
    return 1 if any(f.kind == "misspelling" for f in result.findings) else 0


def render(result, locale):
    lines = []
    for f in result.findings:
        if f.kind == "misspelling":
            where = "" if f.line_changed is None else (" [line changed]" if f.line_changed else " [line not changed]")
            lines.append('FAIL  %s:%d:%d  misspelling: "%s"%s' % (f.path, f.row, f.col, f.word, where))
        else:
            lines.append('WARN  %s:%d:%d  regional preference: "%s" is an American spelling; this repository uses %s'
                         % (f.path, f.row, f.col, f.word, locale))
    fails = sum(1 for f in result.findings if f.kind == "misspelling")
    warns = len(result.findings) - fails
    lines.append("spelling %s: %d failure(s), %d warning(s); %d file(s) checked, %d excluded by the repository's cspell "
                 "configuration; preference: %s" % (locale, fails, warns, result.checked, result.excluded, result.preference))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m quality.check_spelling", description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="*", help="Markdown files to check, relative to the working directory")
    parser.add_argument("--locale", help="en-CA, en-US or en-GB; default is the language in cspell.json, else en-US")
    parser.add_argument("--changed-from", metavar="BASE", help="check files changed since this reference")
    parser.add_argument("--preference", choices=("added", "all", "off"), default="added")
    args = parser.parse_args(argv)
    cwd = os.getcwd()
    try:
        locale = args.locale or declared_locale(cwd) or "en-US"
        added = None
        files = list(args.paths)
        if args.changed_from:
            added = gitdiff.changes(args.changed_from, cwd)
            files = sorted(set(files) | set(added)) if files else sorted(added)
        elif not files:
            parser.error("name files to check, or give --changed-from BASE")
        result = check(locale, files, cwd, added=added, preference=args.preference)
    except (ToolError, gitdiff.GitError, ValueError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    print(render(result, locale))
    return exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
