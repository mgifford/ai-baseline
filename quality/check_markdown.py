# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Markdown structure checks with markdownlint-cli2. It reads files and never changes them.

What markdownlint can establish: heading order, list and table structure, code fences, image
alternate text being present, reference links that resolve, raw HTML outside an allowlist.
What it cannot: whether alternate text is good, whether a heading is meaningful, whether a
Mermaid diagram is valid, or whether a link target exists.

markdownlint-cli2 behaviour used here (https://github.com/DavidAnson/markdownlint-cli2):
findings go to stderr as "path:line[:column] error MDnnn/name message", a summary line
"Linting: N files" goes to stdout, exit 0 is clean, 1 is findings, 2 is a configuration error.
A path with the prefix ":" is a literal file, not a glob. A glob that matches nothing exits 0,
so every file is passed as a literal path and the number of files linted is checked.
Limit: a file that the repository's own "ignores" setting excludes is still counted in that
number and gives no finding, so this check cannot report such exclusions.
"""
import os
import re
import subprocess
from collections import namedtuple

from quality import tools
from quality.tools import ToolError, ToolMissing

REPO_CONFIGS = (
    ".markdownlint-cli2.jsonc", ".markdownlint-cli2.yaml", ".markdownlint-cli2.cjs", ".markdownlint-cli2.mjs",
    ".markdownlint.jsonc", ".markdownlint.json", ".markdownlint.yaml", ".markdownlint.yml",
    ".markdownlint.cjs", ".markdownlint.mjs",
)
BASELINE = tools.CONFIG / "markdownlint" / "baseline.jsonc"
FINDING = re.compile(r"^(?P<path>.+?):(?P<row>\d+)(?::(?P<col>\d+))? (?P<severity>error|warning) "
                     r"(?P<rule>MD\d{3})/(?P<name>\S+) (?P<message>.*)$")
LINTING = re.compile(r"^Linting: (\d+) files?$", re.MULTILINE)

Finding = namedtuple("Finding", "path row col rule name message line_changed")
Result = namedtuple("Result", "findings linted")


def repo_has_config(cwd):
    return any(os.path.exists(os.path.join(str(cwd), name)) for name in REPO_CONFIGS)


def build_command(exe, files, config):
    """The command line. There is no --fix and no --format: this check never writes."""
    command = [exe]
    if config:
        command += ["--config", str(config)]
    return command + [":" + path for path in files]


def check(files, cwd, added=None, config=None):
    """Lint the files. Uses the repository's own markdownlint configuration if it has one,
    else the shared baseline. config overrides both (tests use it).

    added maps paths to their added line numbers, only to say whether a finding is on a changed line.
    """
    exe = tools.node_tool("markdownlint-cli2")
    if exe is None:
        raise ToolMissing("markdownlint-cli2 is not installed. Run: npm ci")
    if not files:
        return Result([], 0)
    if config is None and not repo_has_config(cwd):
        config = BASELINE
    done = subprocess.run(build_command(exe, files, config), cwd=str(cwd), capture_output=True, text=True, timeout=300)
    if done.returncode not in (0, 1):
        raise ToolError("markdownlint-cli2 exited %d: %s" % (done.returncode, (done.stdout + done.stderr).strip()[-400:]))
    summary = LINTING.search(done.stdout)
    if not summary:
        raise ToolError("markdownlint-cli2 gave no 'Linting: N files' line: %s" % done.stdout.strip()[-300:])
    linted = int(summary.group(1))
    findings = []
    for line in done.stderr.splitlines():
        match = FINDING.match(line)
        if match:
            path, row = match.group("path"), int(match.group("row"))
            changed = None if added is None else row in added.get(path, ())
            findings.append(Finding(path, row, int(match.group("col") or 0), match.group("rule"),
                                    match.group("name"), match.group("message"), changed))
    if done.returncode == 1 and not findings:
        raise ToolError("markdownlint-cli2 exited 1 but no finding could be read: %s" % done.stderr.strip()[-300:])
    if linted != len(files):
        raise ToolError("markdownlint-cli2 linted %d of %d files" % (linted, len(files)))
    return Result(findings, linted)


def exit_code(result):
    return 1 if result.findings else 0


def render(result):
    lines = []
    for f in result.findings:
        where = "" if f.line_changed is None else (" [line changed]" if f.line_changed else " [line not changed]")
        lines.append("FAIL  %s:%d%s  %s/%s %s%s" % (f.path, f.row, ":%d" % f.col if f.col else "", f.rule, f.name,
                                                   f.message, where))
    lines.append("markdown: %d finding(s); %d file(s) passed to markdownlint-cli2 (files that its own configuration "
                 "ignores are counted but not checked, and it does not say which)" % (len(result.findings), result.linted))
    return "\n".join(lines)
