# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers shared by the quality tests: find an installed tool, run it, read its report.

Tool behaviour used here is documented at https://cspell.org/docs/getting-started/ and in
the "lint" help of the pinned cspell. The report format is the one written by the
@cspell/cspell-json-reporter package that cspell installs with itself.
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from quality import check_spelling, tools

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "quality" / "fixtures"
CONFIG = ROOT / "quality" / "config"
NODE_BIN = ROOT / "node_modules" / ".bin"


ToolError = tools.ToolError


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


def path_tool(name, hint):
    """Path to a tool on PATH, with the same skip-or-fail policy as node_tool."""
    path = tools.path_tool(name)
    if path:
        return path
    message = "%s is not installed: %s" % (name, hint)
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
    "flagged" is true for a word that a flagWords list rejects, and false for a word that is
    only unknown. Raises ToolError when cspell fails, and also when it reads fewer files than
    were named: cspell exits 1 with no findings when it finds no file, which must not pass.
    """
    node_tool("cspell")
    files = [os.path.relpath(str(path), str(cwd)) if os.path.isabs(str(path)) else str(path) for path in files]
    report = check_spelling.run_cspell(configs, files, cwd)
    if report.checked != len(files):
        raise ToolError("cspell read %s of %d files" % (report.checked, len(files)))
    return report.issues


def words(issues, path, flagged=None):
    """Lowercase words reported for one file. flagged=True or False keeps only that kind."""
    return {
        issue["text"].lower() for issue in issues
        if issue["file"] == str(path) and (flagged is None or issue["flagged"] == flagged)
    }


class GitRepo:
    """A throwaway git repository for tests. Commits are made with a fixed test identity."""

    def __init__(self, test, branch="main"):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.path = os.path.realpath(self.tmp.name)
        self.git("init", "-q", "-b", branch)

    def git(self, *args):
        done = subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
            + list(args), cwd=self.path, check=True, capture_output=True)
        return done.stdout.decode("utf-8", "replace")

    def write(self, name, text="# Title\n\nText.\n"):
        path = os.path.join(self.path, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def remove(self, name):
        os.remove(os.path.join(self.path, name))

    def commit(self, message="change"):
        """Stage everything and commit. Returns the new commit's SHA."""
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.sha()

    def sha(self, ref="HEAD"):
        return self.git("rev-parse", ref).strip()
