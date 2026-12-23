# Changelog

What each release changed. A rule removed or changed so that an agent must act differently is a major change. A new file or rule is a minor change. Wording that does not change what an agent does is a patch.

## Unreleased

Added a startup check for prior lessons to this repository and its reusable agent section.

Added optional session continuity skills and restart fields in the handoff template.

Cleared the findings that this repository's own checks reported on its Markdown. `VERIFICATION.md` uses the en-US spelling "behavior". The prompts in `TEMPLATE.md` are in code spans, because some were read as HTML and did not show on a rendered page. `cspell.json` accepts a surname, and `.markdownlint-cli2.jsonc` has one exception each for `AGENTS-section.md` and `PROVENANCE.md`. The shared baseline is unchanged.

## v1.0.0 - 2026-12-11

Optional documentation checks and the files that support them. The documents themselves are unchanged.

- `README.md` and `CONTRIBUTING.md`: the "documents only, nothing to install" sentences now say that the documents need nothing installed and that the optional checks use pinned Node tools. The license section names the CC0-1.0 files and the `@cspell/dict-en-ca` dependency.
- `SECURITY.md`, `.github/CODEOWNERS` and `.gitignore`: new.
- `LICENSES/CC0-1.0.txt`: the CC0-1.0 legal code, from the Creative Commons website, for files that other repositories copy.
- `package.json` and `package-lock.json`: pin `cspell`, `@cspell/dict-en-ca` and `markdownlint-cli2`.
- `lychee.toml`, `quality/config/lychee/lychee.toml` and `quality/check_links.py`: link checks with Lychee. Missing local files, missing anchors and unreadable addresses fail. Links to other sites are reported with what could not be verified, and links that were not checked are counted as skipped. Lychee is a separate program that `npm ci` does not install.
- `quality/config/markdownlint/baseline.jsonc`: MD060 (table pipe spacing) is off in the shared baseline. It checks only how the pipes are written in the source, so the shown table is the same, and enforcing it would change files that did not otherwise change. This repository's own `.markdownlint-cli2.jsonc` no longer overrides it.
- `quality/run.py` and `quality/README.md`: one command, `python3 quality/run.py --profile markdown`, runs spelling, Markdown structure and links with one exit code (0 no failure, 1 a failure, 2 a check could not run). `--print-config` shows the tools, locale and configuration files in use. The README says what each check cannot tell you.
- `quality/check_spelling.py`, `quality/check_markdown.py`, `quality/config/` and `quality/dictionaries/`: spelling with `cspell` (en-CA, en-US and en-GB, with an en-CA regional preference that warns on added lines), Markdown structure with `markdownlint-cli2`, and four shared word lists. `cspell.json`, `.markdownlint-cli2.jsonc` and `lychee.toml` are this repository's own settings.

## v0.1.0 - 2026-12-08

First public release, documents only.

- `AGENTS-section.md`: the section to append to a project's `AGENTS.md`.
- `VERIFICATION.md`: the smallest meaningful check before claiming a task is done, including the accessibility check.
- `UNTRUSTED_CONTENT.md`: text an agent must treat as data.
- `PROVENANCE.md`: original code, citation and the AI disclosure note.
- `HANDOFF_NOTE_TEMPLATE.md` and `TEMPLATE.md`: structures for handoff notes and reflections.
- `README.md` and `LICENSE` (AGPL-3.0-or-later).

Not included yet: the untrusted-content scanner, the sync and bootstrap scripts, the handoff validator, and pinning to a released baseline.
