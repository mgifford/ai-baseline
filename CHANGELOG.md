# Changelog

What each release changed. A rule removed or changed so that an agent must act differently is a major change. A new file or rule is a minor change. Wording that does not change what an agent does is a patch.

## Unreleased (planned v1.1.0)

Added a startup check for prior lessons to this repository and its reusable agent section.

Added optional session continuity skills and restart fields in the handoff template.

Change-aware checks in GitHub Actions (Phase 3). These change no document. Design and decisions: `quality/docs/phase-3-design.md`.

- `.github/workflows/docs-quality.yml`: new reusable workflow. Other repositories call it pinned to a commit SHA, with `contents: read` only. On a pull request it checks what the pull request changed, and on any other event every Markdown file in scope. It writes a job summary and a report artifact. Inputs and outputs are listed in `quality/README.md`.
- `.github/workflows/ci.yml`: new. This repository's own checks, on pull requests and manual runs only: the test suite on Python 3.9 with every tool required, and the reusable workflow on this repository's Markdown.
- `quality/examples/docs-quality-caller.yml`: new, CC0-1.0. A caller workflow to copy.
- `quality/detect_changes.py` and `quality/impact.py`: new. They read the changes between two commits (renames and names with spaces included) and decide which files each check reads, and why. A changed configuration file that a check reads widens that check to every file in scope.
- `quality/report.py`: new. The JSON report and the Markdown job summary. Repository text in the summary is escaped.
- `quality/run.py`: new `--plan`, `--report` and `--summary` options. The text output now says `warning` for a check with only non-failing findings, and `unverified` for links that could not be confirmed, where it used to say `passed`. Exit codes are unchanged.
- `quality/install_tool.py` and `quality/config/pins.json`: new. Install Lychee 0.24.2 and actionlint 1.7.12 from their release assets, refused unless the SHA-256 matches the pin.
- `quality/ci.py`: new. The steps the reusable workflow runs: input checks, the choice of base and head, and step outputs from fixed values only.
- `quality/tests/`: tests for all of the above, including the workflows' permissions, pins, triggers and inputs, and actionlint when it is installed.
- `cspell.json`: adds `lycheecache`, `lycheeignore`, `lycheeverse` and `mgifford`.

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
