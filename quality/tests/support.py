# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers shared by the quality tests: find an installed tool, run it, read its report.

Tool behaviour used here is documented at https://cspell.org/docs/getting-started/ and in
the "lint" help of the pinned cspell. The report format is the one written by the
@cspell/cspell-json-reporter package that cspell installs with itself.
"""
import json
import os
import subprocess
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "quality" / "fixtures"
CONFIG = ROOT / "quality" / "config"
NODE_BIN = ROOT / "node_modules" / ".bin"


class ToolError(Exception):
    """A tool did not run or did not produce a readable report. That is not a finding."""


def node_tool(name):
    """Path to a Node tool that `npm ci` installed.

    A missing tool skips the test and says why. With QUALITY_REQUIRE_TOOLS=1 (set it in CI)
    a missing tool fails instead, so a skipped check can never pass as a passed one.
    """
    path = NODE_BIN / name
    if path.exists():
        return str(path)
    message = "%s is not installed: run npm ci" % name
    if os.environ.get("QUALITY_REQUIRE_TOOLS") == "1":
        raise AssertionError(message)
    raise unittest.SkipTest(message)


def node_module_file(relative):
    """A file inside node_modules, with the same skip-or-fail policy as node_tool."""
    path = ROOT / "node_modules" / relative
    if path.exists():
        return path
    message = "%s is not installed: run npm ci" % relative
    if os.environ.get("QUALITY_REQUIRE_TOOLS") == "1":
        raise AssertionError(message)
    raise unittest.SkipTest(message)


def cspell_issues(configs, files, cwd=ROOT):
    """Run cspell with exactly these configuration files and return its issues.

    Returns a list of dicts with the keys file (relative to cwd), row, col, text and flagged.
    "flagged" is true for a word that a flagWords list or a forbidden-words dictionary
    rejects, and false for a word that is only unknown.
    Raises ToolError when cspell fails to read a configuration or a file, or checks fewer
    files than were named, because cspell exits 1 both for findings and for those cases and
    reports "No files found to check" with zero issues.
    """
    command = [
        node_tool("cspell"), "lint", "--no-progress", "--no-summary", "--no-config-search",
        "--reporter", "@cspell/cspell-json-reporter",
    ]
    for config in configs:
        command += ["--config", str(config)]
    files = [os.path.relpath(str(path), str(cwd)) if os.path.isabs(str(path)) else str(path) for path in files]
    command += files
    done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=120)
    if done.returncode not in (0, 1):
        raise ToolError("cspell exited %d: %s" % (done.returncode, done.stderr.strip()[:400]))
    try:
        report = json.loads(done.stdout)
        result = report["result"]
    except (ValueError, KeyError):
        raise ToolError("cspell gave no report: %s %s" % (done.stdout.strip()[:300], done.stderr.strip()[:300]))
    if result.get("files") != len(files):
        # cspell exits 1 with "No files found to check" and no errors when every path is ignored.
        raise ToolError("cspell checked %s of %d files: %s" % (result.get("files"), len(files), done.stderr.strip()[:200]))
    if result.get("errors"):
        raise ToolError("cspell reported %s errors: %s" % (result["errors"], json.dumps(report.get("error"))[:300]))
    issues = []
    base = os.path.realpath(str(cwd))
    for item in report["issues"]:
        path = os.path.realpath(unquote(item["uri"][len("file://"):]))
        issues.append({
            "file": os.path.relpath(path, base),
            "row": item["row"],
            "col": item["col"],
            "text": item["text"],
            "flagged": bool(item.get("isFlagged")),
        })
    return issues


def words(issues, path, flagged=None):
    """Lowercase words reported for one file. flagged=True or False keeps only that kind."""
    return {
        issue["text"].lower() for issue in issues
        if issue["file"] == str(path) and (flagged is None or issue["flagged"] == flagged)
    }
