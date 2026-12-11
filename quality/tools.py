# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locate the tools the checks run, and the error type for "the tool did not run"."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "quality" / "config"
NODE_BIN = ROOT / "node_modules" / ".bin"


class ToolError(Exception):
    """A tool did not run or gave no readable report. That is an infrastructure error, not a finding."""


class ToolMissing(ToolError):
    """A tool is not installed. The message says how to install it."""


def node_tool(name):
    """Path to a Node tool that `npm ci` installed in this repository, or None."""
    path = NODE_BIN / name
    return str(path) if path.exists() else None


def path_tool(name):
    """Path to a tool on PATH, or None."""
    return shutil.which(name)
