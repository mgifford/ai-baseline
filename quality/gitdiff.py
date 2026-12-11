# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files and which lines changed since a base, read from git.

The base is compared with the working tree, so uncommitted edits and new untracked
files count as changes. The comparison starts at the merge base of the base and HEAD.
Documented at https://git-scm.com/docs/git-diff (--name-status, -z, --unified=0).
"""
import os
import re
import subprocess

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


class GitError(Exception):
    """git could not answer. The change set is unknown, which is not the same as empty."""


def git(args, cwd):
    done = subprocess.run(["git", "-c", "core.quotePath=false"] + list(args), cwd=str(cwd), capture_output=True)
    if done.returncode != 0:
        raise GitError("git %s failed: %s" % (" ".join(args[:2]), done.stderr.decode("utf-8", "replace").strip()[:300]))
    return done.stdout


def merge_base(base, cwd):
    """Verified merge base of a reference and HEAD. Raises GitError for a missing reference."""
    if not base or base.startswith("-"):
        raise GitError("not a usable reference: %r" % (base,))
    try:
        sha = git(["rev-parse", "--verify", "--quiet", base + "^{commit}"], cwd).decode().strip()
    except GitError:
        raise GitError("base reference not found: %r. Fetch it, or check the name." % (base,))
    return git(["merge-base", sha, "HEAD"], cwd).decode().strip()


def added_line_numbers(patch):
    """Line numbers, in the new file, of every added line in a --unified=0 patch."""
    lines = set()
    for match in HUNK.finditer(patch):
        start = int(match.group(1))
        count = 1 if match.group(2) is None else int(match.group(2))
        lines.update(range(start, start + count))
    return lines


def _paths(raw):
    """Parse `git diff -z --name-status` output into (status, old, new) tuples."""
    tokens = [t for t in raw.split(b"\0") if t != b""]
    result, i = [], 0
    while i < len(tokens):
        status = tokens[i].decode()
        width = 2 if status[0] in "RC" else 1
        names = [os.fsdecode(t) for t in tokens[i + 1:i + 1 + width]]
        result.append((status, names[0], names[-1]))
        i += 1 + width
    return result


def changes(base, cwd, suffixes=(".md",)):
    """Return {path: set of added line numbers} for added, copied, modified, renamed and untracked files.

    Deleted files are not included. Only paths ending in one of the suffixes are returned.
    """
    mb = merge_base(base, cwd)
    found = {}
    for status, old, new in _paths(git(["diff", "-z", "--name-status", "-M", "--diff-filter=ACMR", mb], cwd)):
        if not new.endswith(tuple(suffixes)):
            continue
        spec = [":(literal)" + old, ":(literal)" + new] if old != new else [":(literal)" + new]
        patch = git(["diff", "--unified=0", "--no-color", "-M", mb, "--"] + spec, cwd).decode("utf-8", "replace")
        found[new] = added_line_numbers(patch)
    for raw in git(["ls-files", "--others", "--exclude-standard", "-z"], cwd).split(b"\0"):
        name = os.fsdecode(raw)
        if name and name.endswith(tuple(suffixes)) and name not in found:
            with open(os.path.join(str(cwd), name), encoding="utf-8", errors="replace") as handle:
                found[name] = set(range(1, sum(1 for _ in handle) + 1))
    return found
