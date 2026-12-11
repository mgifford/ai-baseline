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
import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
from collections import namedtuple

if __package__ in (None, ""):  # started as "python3 quality/detect_changes.py"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quality import check_markdown, check_spelling, gitdiff, impact, jsonc  # noqa: E402

SCHEMA_VERSION = 1
MARKDOWN = (".md",)
CHANGED = ("added", "modified", "renamed", "copied", "type-changed")
MAX_LISTED = 50
MAX_CONFIG_FILES = 20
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


def _show(head, path, cwd):
    """A file's text in the head commit, or None if it is not there."""
    code, out, _ = _git(["cat-file", "blob", "%s:%s" % (head, path)], cwd)
    return out.decode("utf-8", "replace") if code == 0 else None


def _local(base_dir, value):
    """A configuration reference as a repository path, or None for a package name, URL or outside path."""
    if not isinstance(value, str) or "://" in value or value.startswith(("/", "~")):
        return None
    path = posixpath.normpath(posixpath.join(base_dir, value))
    return None if path.startswith("..") else path


def _follow(head, cwd, roots, references):
    """Every repository file reachable from the root configuration files through references(document)."""
    seen, queue = set(), [r for r in roots if _show(head, r, cwd) is not None]
    while queue and len(seen) < MAX_CONFIG_FILES:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        text = _show(head, path, cwd)
        if text is None or not path.endswith((".json", ".jsonc")):
            continue
        try:
            document = jsonc.loads(text)
        except ValueError:
            continue
        for value in references(document) if isinstance(document, dict) else ():
            target = _local(posixpath.dirname(path), value)
            if target and target not in seen and _show(head, target, cwd) is not None:
                queue.append(target)
    return seen


def _cspell_references(document):
    imports = document.get("import") or []
    values = [imports] if isinstance(imports, str) else list(imports) if isinstance(imports, list) else []
    for definition in document.get("dictionaryDefinitions") or []:
        if isinstance(definition, dict):
            values.append(definition.get("path"))
    return values


def _markdownlint_references(document):
    config = document.get("config")
    values = [document.get("extends")]
    if isinstance(config, dict):
        values.append(config.get("extends"))
    return values


def config_dependencies(head, cwd):
    """Files that the repository's own spelling and markdownlint configuration read, at the head commit.

    Only JSON and JSONC files are followed. A package name or URL is not a repository file and
    is ignored here; package.json covers packages.
    """
    return {
        "spelling": _follow(head, cwd, check_spelling.REPO_CONFIGS, _cspell_references),
        "markdown": _follow(head, cwd, check_markdown.REPO_CONFIGS, _markdownlint_references),
    }


def _ranges(lines):
    ranges = []
    for n in sorted(lines):
        if ranges and n == ranges[-1][1] + 1:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    return ranges


def _change_dict(change):
    entry = {"status": change.status, "path": change.path}
    if change.old_path:
        entry["oldPath"] = change.old_path
    if change.similarity is not None:
        entry["similarity"] = change.similarity
    if change.status == "unknown":
        entry["code"] = change.code
    return entry


def build_plan(cwd, head="HEAD", base=None, profile="markdown", checks="", paths="", fallback=False,
               self_check=False, full_reason=None):
    """The verification plan as a dict (schemaVersion 1). See quality/docs/phase-3-design.md, section 5.

    base None means a full plan. With fallback, a detection error gives a full plan whose
    scopeReason names the error; without it the error is raised. Either way an invalid head,
    or a full plan with no Markdown file in scope, raises DetectionError: there is nothing a
    fallback could check.
    """
    path_filter = PathFilter(paths)
    selected = impact.selected_checks(profile, checks)
    head_sha = resolve(head, cwd)
    plan = {"schemaVersion": SCHEMA_VERSION, "profile": profile, "scope": "changed", "scopeReason": "",
            "fallback": False, "base": None, "head": head_sha, "mergeBase": None, "paths": path_filter.patterns,
            "markdownInScope": 0, "changes": [], "checks": [], "skipped": impact.not_run(profile, selected),
            "notEvaluated": {"count": 0, "paths": []}, "addedLines": {}}
    markdown = markdown_files(head_sha, cwd, path_filter)
    plan["markdownInScope"] = len(markdown)
    checks_by_name, not_evaluated = None, []
    if base is None:
        plan["scope"] = "full"
        plan["scopeReason"] = full_reason or "no base was given, so every Markdown file in scope is checked"
    else:
        try:
            base_sha = resolve(base, cwd)
            mb = merge_base(base_sha, head_sha, cwd)
            changes = read_changes(mb, head_sha, cwd)
            checks_by_name, not_evaluated = impact.classify(
                changes, markdown, selected, config_dependencies(head_sha, cwd), self_check)
            wanted = {f for entry in checks_by_name.values() for f in entry["files"]}
            added = {c.path: _ranges(added_lines(mb, head_sha, c, cwd))
                     for c in changes if c.status in CHANGED and c.path in wanted}
        except DetectionError as error:
            if not fallback:
                raise
            plan.update(scope="full", fallback=True, scopeReason=(
                "change detection failed (%s), so every Markdown file in scope is checked instead" % error))
        else:
            plan.update(base=base_sha, mergeBase=mb, changes=[_change_dict(c) for c in changes], addedLines=added,
                        scopeReason="changes from the merge base %s to %s" % (mb[:12], head_sha[:12]))
    if plan["scope"] == "full":
        if not markdown:
            where = "paths %s" % ", ".join(path_filter.patterns) if path_filter.patterns else "this repository"
            raise DetectionError("no tracked Markdown file matches %s, so a full run would check nothing" % where)
        checks_by_name = {name: {"files": list(markdown), "reasons": ["full scope"]} for name in selected}
        if "links" in checks_by_name:
            checks_by_name["links"]["localOnlyFiles"] = []
    plan["checks"] = [dict(id=name, **checks_by_name[name]) for name in selected]
    plan["notEvaluated"] = {"count": len(not_evaluated), "paths": not_evaluated[:MAX_LISTED]}
    return plan


def describe(plan):
    """The plan as a few lines of text for a log, before any check runs."""
    lines = ["Plan: profile %s, %s scope%s" % (plan["profile"], plan["scope"], " (fallback)" if plan["fallback"] else ""),
             "  why: %s" % plan["scopeReason"],
             "  changed files: %d; Markdown files in scope: %d; changed files no check reads: %d"
             % (len(plan["changes"]), plan["markdownInScope"], plan["notEvaluated"]["count"])]
    for check in plan["checks"]:
        extra = ""
        if check.get("localOnlyFiles"):
            extra = ", plus %d for local targets only" % len(check["localOnlyFiles"])
        shown = ", ".join(repr(f) for f in check["files"][:10])
        more = " and %d more" % (len(check["files"]) - 10) if len(check["files"]) > 10 else ""
        lines.append("  %s: %d file(s)%s%s. %s" % (check["id"], len(check["files"]), extra,
                                                   (": " + shown + more) if shown else "", "; ".join(check["reasons"])))
    for item in plan["skipped"]:
        lines.append("  %s: not run (%s)" % (item["id"], item["reason"]))
    return "\n".join(lines)


def main(argv=None, cwd=None):
    parser = argparse.ArgumentParser(prog="python3 quality/detect_changes.py",
                                     description="Write the verification plan for a change, as JSON.")
    parser.add_argument("--base", help="base reference; without it every Markdown file in scope is checked")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--profile", default="markdown")
    parser.add_argument("--checks", default="", help="comma-separated subset of the profile's checks")
    parser.add_argument("--paths", default="", help="globs, one per line; a line starting with ! excludes")
    parser.add_argument("--fallback", choices=("none", "full"), default="none",
                        help="full: a detection error gives a full plan that says why, instead of exit 2")
    parser.add_argument("--self-check", action="store_true", help="files under quality/ count as configuration")
    parser.add_argument("--output", help="write the JSON here and print a short description instead")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(str(cwd or os.getcwd()), head=args.head, base=args.base, profile=args.profile,
                          checks=args.checks, paths=args.paths, fallback=args.fallback == "full",
                          self_check=args.self_check)
    except (DetectionError, ValueError) as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    text = json.dumps(plan, indent=2, ensure_ascii=False)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        print(describe(plan))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
