# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which checks a change needs, for Profile A (Markdown). quality/docs/phase-3-design.md, section 6.

| Change                                              | Checks              | Files                         |
| Markdown added, modified, copied, renamed, retyped  | all                 | that file                     |
| Any file deleted or renamed away                    | links, local only   | every Markdown file in scope  |
| A file the spelling configuration is or reads       | spelling            | every Markdown file in scope  |
| A file the markdownlint configuration is or extends | markdown            | every Markdown file in scope  |
| lychee.toml, .lycheeignore                          | links               | every Markdown file in scope  |
| package.json, package-lock.json, .github/workflows/ | all                 | every Markdown file in scope  |
| A git status this module does not know              | all                 | every Markdown file in scope  |
| Anything else                                       | none                | listed as not evaluated       |

Inside a changed-scope plan, the links check requests external links only for changed files;
every other file is checked for local targets and anchors only. Inbound references to a removed
file are found that way, without a dependency map. When the repository checks itself
(self_check), the shared configuration, the word lists and the check modules directly under
quality/ count as configuration for every check. Tests and fixtures do not.
"""
from quality import check_markdown, check_spelling

PROFILES = {"markdown": ("spelling", "markdown", "links")}
NOT_IN_PROFILE = {"markdown": ("mermaid", "accessibility")}

SPELLING_NAMES = tuple(check_spelling.REPO_CONFIGS) + ("cspell.yaml", "cspell.yml")
SPELLING_PREFIXES = ("cspell.config.", ".cspell.config.")
MARKDOWN_NAMES = tuple(check_markdown.REPO_CONFIGS)
LINKS_NAMES = ("lychee.toml", ".lycheeignore")
EVERY_CHECK_NAMES = ("package.json", "package-lock.json")
EVERY_CHECK_PREFIXES = (".github/workflows/",)
SELF_PREFIXES = ("quality/config/", "quality/dictionaries/")
NOTHING_CHANGED = "no Markdown file in scope changed"


def selected_checks(profile, checks=""):
    """The checks to run, in the profile's order. Raises ValueError for anything unknown."""
    if profile not in PROFILES:
        raise ValueError("unknown profile %r; use one of: %s" % (profile, ", ".join(sorted(PROFILES))))
    available = PROFILES[profile]
    if not (checks or "").strip():
        return available
    names = [n.strip() for n in checks.split(",")]
    if not all(names):
        raise ValueError("checks %r has an empty name; use a comma-separated list of: %s" % (checks, ", ".join(available)))
    unknown = [n for n in names if n not in available]
    if unknown:
        raise ValueError("unknown check(s) %s for profile %s; use: %s" % (", ".join(unknown), profile, ", ".join(available)))
    return tuple(n for n in available if n in names)


def not_run(profile, selected):
    """Checks of the profile that were not selected, then checks that are not in the profile."""
    skipped = [{"id": n, "reason": "not selected by the checks input"} for n in PROFILES[profile] if n not in selected]
    return skipped + [{"id": n, "reason": "not part of profile %s" % profile} for n in NOT_IN_PROFILE[profile]]


def is_part_of_the_checks(path):
    """True for the files that decide what the checks report: shared configuration, word lists, check code."""
    top_level_code = path.startswith("quality/") and path.count("/") == 1 and path.endswith(".py")
    return path.startswith(SELF_PREFIXES) or top_level_code


def configuration_checks(path, dependencies, self_check=False):
    """The checks whose configuration this path is part of, as a set."""
    found = set()
    if path in SPELLING_NAMES or path.startswith(SPELLING_PREFIXES) or path in dependencies.get("spelling", ()):
        found.add("spelling")
    if path in MARKDOWN_NAMES or path in dependencies.get("markdown", ()):
        found.add("markdown")
    if path in LINKS_NAMES:
        found.add("links")
    if path in EVERY_CHECK_NAMES or path.startswith(EVERY_CHECK_PREFIXES):
        found.update(("spelling", "markdown", "links"))
    if self_check and is_part_of_the_checks(path):
        found.update(("spelling", "markdown", "links"))
    return found


def classify(changes, markdown, selected, dependencies, self_check=False):
    """Turn a change list into per-check file lists.

    changes: detect_changes.Change tuples. markdown: every tracked Markdown file in scope at the
    head commit (the paths filter already applied). selected: check names. dependencies: the
    files each tool's repository configuration reads, as {"spelling": set, "markdown": set}.

    Returns (checks, not_evaluated). checks maps each selected name to {"files", "reasons"},
    plus "localOnlyFiles" for links. not_evaluated lists changed paths no selected check reads.
    """
    in_scope = set(markdown)
    files = {name: set() for name in selected}
    wide = set()
    local_only = set()
    reasons = {name: [] for name in selected}
    not_evaluated = []

    def note(name, reason):
        if reason not in reasons[name]:
            reasons[name].append(reason)

    def widen(name, reason):
        if name == "links":
            local_only.update(in_scope)
        else:
            wide.add(name)
        note(name, reason)

    for change in changes:
        used = False
        if change.status == "unknown":
            for name in selected:
                widen(name, "git reported status %s for %s, so everything in scope is checked" % (change.code, change.path))
            continue
        if change.status != "deleted" and change.path.endswith(".md") and change.path in in_scope:
            for name in selected:
                files[name].add(change.path)
                note(name, "changed Markdown")
            used = True
        removed = change.path if change.status == "deleted" else change.old_path if change.status == "renamed" else None
        if removed and "links" in selected:
            widen("links", "%s was removed: inbound references" % removed)
            used = True
        for path in [change.path] + ([change.old_path] if change.old_path else []):
            for name in configuration_checks(path, dependencies, self_check):
                if name in selected:
                    why = "is part of the checks themselves" if self_check and is_part_of_the_checks(path) \
                        else "is configuration that %s reads" % name
                    widen(name, "%s changed, and %s" % (path, why))
                    used = True
        if not used:
            not_evaluated.append(change.path)

    result = {}
    for name in selected:
        chosen = in_scope if name in wide else files[name]
        entry = {"files": sorted(chosen), "reasons": reasons[name] or [NOTHING_CHANGED]}
        if name == "links":
            entry["localOnlyFiles"] = sorted(local_only - chosen)
        result[name] = entry
    return result, sorted(not_evaluated)
