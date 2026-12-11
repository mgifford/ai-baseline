# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What changed between two commits, read from git, for change-aware CI.

Rules (quality/docs/phase-3-design.md, section 5):
- Every reference is verified as a commit before use. One that starts with "-" is refused.
- The diff starts at the merge base of base and head, never at "HEAD~1".
- Names are read from `git diff --name-status -z`, split on NUL bytes, so spaces, newlines,
  quotes and accented letters pass through unchanged.
- This module never fetches. A shallow clone that lacks the merge base is an error that says
  how much history to fetch.
- A failure raises DetectionError. It is never turned into an empty change set here.

Commits are compared with each other, not with the working tree, so files written while checks
run (caches, node_modules) can never count as changes. git behaviour used here is documented at
https://git-scm.com/docs/git-diff, https://git-scm.com/docs/git-merge-base and
https://git-scm.com/docs/git-ls-tree.
"""
import os
import re
import subprocess
from collections import namedtuple

from quality import gitdiff

MARKDOWN = (".md",)
STATUS_NAMES = {"A": "added", "M": "modified", "D": "deleted", "T": "type-changed", "R": "renamed", "C": "copied"}
MAX_PATTERNS = 100
MAX_PATTERN_LENGTH = 200
PATTERN_CHARS = re.compile(r"^[A-Za-z0-9._\-/*? ()+@,=~]+$")

Change = namedtuple("Change", "status path old_path similarity code")


class DetectionError(gitdiff.GitError):
    """The change set could not be read. It is unknown, which is not the same as empty."""


def _git(args, cwd):
    done = subprocess.run(["git", "-c", "core.quotePath=false"] + list(args), cwd=str(cwd), capture_output=True)
    return done.returncode, done.stdout, done.stderr.decode("utf-8", "replace").strip()


def resolve(ref, cwd):
    """The full SHA of the commit a reference names. Raises DetectionError otherwise."""
    if not ref or ref.startswith("-"):
        raise DetectionError("not a usable reference: %r" % (ref,))
    code, out, _ = _git(["rev-parse", "--verify", "--quiet", ref + "^{commit}"], cwd)
    if code != 0:
        raise DetectionError("reference not found, or not a commit: %r. Fetch it, or check the name." % (ref,))
    return out.decode().strip()


def is_shallow(cwd):
    code, out, _ = _git(["rev-parse", "--is-shallow-repository"], cwd)
    return code == 0 and out.decode().strip() == "true"


def merge_base(base, head, cwd):
    """The merge base of two verified commits. Raises DetectionError when there is none."""
    code, out, err = _git(["merge-base", base, head], cwd)
    if code == 0:
        return out.decode().strip()
    if code == 1 and not err:
        if is_shallow(cwd):
            raise DetectionError("this is a shallow clone and it does not contain the merge base of %s and %s. "
                                 "Fetch more history (for example fetch-depth: 0)." % (base[:12], head[:12]))
        raise DetectionError("%s and %s have no common history, so there is no merge base" % (base[:12], head[:12]))
    raise DetectionError("git merge-base failed: %s" % err[:300])


def parse_name_status(raw):
    """Parse `git diff --name-status -z` output into Change tuples.

    Renames and copies carry a similarity score and two names. A status letter this module does
    not know is kept as "unknown" with its letter, so the caller can widen the checks.
    """
    tokens = raw.split(b"\0")
    if tokens and tokens[-1] == b"":
        tokens.pop()
    changes, i = [], 0
    while i < len(tokens):
        status = tokens[i].decode("ascii", "replace")
        letter = status[:1]
        width = 2 if letter in "RC" else 1
        names = [os.fsdecode(t) for t in tokens[i + 1:i + 1 + width]]
        if not status or len(names) != width:
            raise DetectionError("git diff output ended in the middle of a record: %r" % (status,))
        similarity = int(status[1:]) if letter in "RC" and status[1:].isdigit() else None
        name = STATUS_NAMES.get(letter, "unknown")
        old = names[0] if width == 2 else None
        changes.append(Change(name, names[-1], old, similarity, letter))
        i += 1 + width
    return changes


def read_changes(base, head, cwd):
    """Changes from base to head, both verified commit SHAs. base is normally the merge base."""
    code, out, err = _git(["diff", "--name-status", "-z", "-M", "--no-ext-diff", "--no-textconv", base, head], cwd)
    if code != 0:
        raise DetectionError("git diff failed: %s" % err[:300])
    return parse_name_status(out)


def added_lines(base, head, change, cwd):
    """Line numbers in the head version of a changed file that the change added."""
    spec = [":(literal)" + change.path]
    if change.old_path and change.old_path != change.path:
        spec.insert(0, ":(literal)" + change.old_path)
    code, out, err = _git(["diff", "--unified=0", "--no-color", "--no-ext-diff", "--no-textconv", "-M",
                           base, head, "--"] + spec, cwd)
    if code != 0:
        raise DetectionError("git diff failed for %s: %s" % (change.path, err[:300]))
    return gitdiff.added_line_numbers(out.decode("utf-8", "replace"))


def markdown_files(head, cwd, path_filter=None):
    """Tracked Markdown files in the head commit, sorted, that the filter keeps."""
    code, out, err = _git(["ls-tree", "-r", "-z", "--full-tree", head], cwd)
    if code != 0:
        raise DetectionError("git ls-tree failed: %s" % err[:300])
    found = []
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, name = record.partition(b"\t")
        if meta.split(b" ")[1:2] != [b"blob"]:
            continue
        path = os.fsdecode(name)
        if path.endswith(MARKDOWN) and (path_filter is None or path in path_filter):
            found.append(path)
    return sorted(found)


def _glob(pattern):
    """A compiled regular expression for one glob: * within a directory, ** across, ? one character."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z", re.DOTALL)


class PathFilter:
    """The `paths` input: one glob per line, "!" to exclude.

    A path is kept when it matches an include line (or there is none) and no exclude line, so
    the order of lines does not matter. Patterns are matched against the whole repository-relative
    path. Characters with a meaning in other glob dialects ([, {, \\) are refused rather than
    silently taken literally, and so are "..", a leading "/" and an empty "!".
    """

    def __init__(self, text=""):
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        if len(lines) > MAX_PATTERNS:
            raise ValueError("paths has %d lines; the limit is %d" % (len(lines), MAX_PATTERNS))
        self.patterns = lines
        self.includes, self.excludes = [], []
        for line in lines:
            exclude = line.startswith("!")
            pattern = line[1:] if exclude else line
            if len(line) > MAX_PATTERN_LENGTH:
                raise ValueError("a paths line is longer than %d characters" % MAX_PATTERN_LENGTH)
            if not pattern or not PATTERN_CHARS.match(pattern):
                raise ValueError("paths line %r: use letters, digits, spaces and . _ - / * ? ( ) + @ , = ~ only" % line)
            if pattern.startswith("/") or ".." in pattern.split("/"):
                raise ValueError("paths line %r: patterns are relative to the repository root, with no '..'" % line)
            (self.excludes if exclude else self.includes).append(_glob(pattern))

    def __contains__(self, path):
        if self.includes and not any(r.match(path) for r in self.includes):
            return False
        return not any(r.match(path) for r in self.excludes)
