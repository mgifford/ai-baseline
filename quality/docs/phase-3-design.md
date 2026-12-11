# Phase 3 design: change-aware CI

Status: proposal for the owner's approval, 2026-12-11. Nothing described here is built yet.
The reusable workflow's inputs and outputs become a public interface once a caller pins them, so
they are settled here first. Section numbers such as "brief 13" refer to the owner's brief, and
D1 to D10 to the approved proposal. Section 11 lists the decisions to approve.

## 1. What Phase 3 adds

- `quality/detect_changes.py`: reads what changed between two commits and writes a plan (section 5).
- `quality/impact.py`: the Profile A table that turns changed paths into checks (section 6).
- `quality/report.py`: a JSON report and a job summary that keep passed, failed, skipped and
  unverified apart (section 7). `run.py` gains `--plan`, `--report` and `--summary`.
- `quality/install_tool.py` and `quality/config/pins.json`: install Lychee from a pinned release
  asset and check its SHA-256 (section 4).
- `quality/ci.py`: the glue that the workflow runs. It validates inputs, picks the base, runs the
  plan and writes outputs.
- `.github/workflows/docs-quality.yml`: the reusable workflow (section 2).
- `.github/workflows/ci.yml`: this repository's own pull request checks (section 9).
- `quality/examples/docs-quality-caller.yml`: a reference caller under CC0-1.0. It is not
  executable until a release that contains the workflow exists.

All Python is standard library, works on Python 3.9 and is tested with `unittest`.

## 2. Reusable workflow interface

Called as `uses: mgifford/ai-baseline/.github/workflows/docs-quality.yml@<40-character SHA>`.
The caller's job must grant `contents: read`.

### Inputs

| Input | Type | Required | Default | Accepted values |
|---|---|---|---|---|
| `profile` | string | yes | none | `markdown` |
| `locale` | string | no | `""`: the `language` in the repository's `cspell.json`, else `en-US` | `en-CA`, `en-US`, `en-GB` |
| `checks` | string | no | `""`: every check in the profile | comma-separated subset of `spelling`, `markdown`, `links` |
| `paths` | string | no | `""`: every tracked `.md` file | one glob per line; a line starting with `!` excludes |
| `external-links` | boolean | no | `true` | `false` checks local files and anchors only |
| `report-name` | string | no | `docs-quality-report` | 1 to 64 of `A-Z a-z 0-9 . _ -` |
| `timeout-minutes` | number | no | `15` | 1 to 60 |

- `profile` has no default, so a caller always says which profile it wants. A later profile
  cannot then change what an existing caller runs.
- `paths`: `*` matches within one directory, `**` across directories and `?` one character. A
  file is in scope when it matches an include line (or there is none) and no `!` line. Order does
  not matter. `[`, `{`, `..` and a leading `/` are rejected rather than silently ignored.
  Example for ai-home (D9 item 1): `!reflections/**`, `!handoffs/**`, `!archive/**`, `!weekly/**`,
  `!monthly/**`.
- `report-name` exists because artifact names must be unique within a run, so a caller that
  calls the workflow twice needs two names.
- Every input is checked against the table by `ci.py` before anything is installed. A bad value
  exits 2 and names the input and the accepted values.

### Outputs

| Output | Values |
|---|---|
| `result` | The worst check status in the run: `error`, `failed`, `unverified`, `warning`, `passed`, or `unchecked` if no check had anything to check |
| `exit-code` | `0`, `1` or `2` |
| `scope` | `changed` or `full` |
| `report-name` | The artifact name used |

### Permissions, exit codes, limits

- The job declares `permissions: contents: read`. GitHub lets a called workflow only downgrade
  the caller's token, so this caps it even when a caller grants more. No secrets are declared or
  read. Checkout uses the run's automatic token.
- Exit codes are Phase 2's, unchanged: 0 no failure (warnings, unverified and skipped items do not
  fail); 1 at least one confirmed defect; 2 a check could not run, an input was invalid or change
  detection failed without a fallback. 2 outranks 1. The job fails on 1 and 2. The summary's
  first line says which, and `exit-code` carries it to later jobs.
- `runs-on: ubuntu-24.04`, a fixed image rather than `ubuntu-latest`, because the Lychee asset is
  chosen for x86_64 Linux. The job timeout comes from the input. `npm ci` and the Lychee
  download have their own step timeouts.
- No `concurrency` in the reusable workflow. GitHub warns that a called workflow sharing a group
  with its caller cancels the caller. The reference caller sets it instead.
- The workflow never writes to the repository, never comments on pull requests and has no
  schedule (D9).

### Versioning

Callers pin a commit SHA. Tags are for people. In CHANGELOG terms, a new optional input or
output is a minor change. Removing or renaming an input, changing a default, narrowing accepted
values or changing an exit code is a major change.

## 3. How the workflow finds its own configuration (D4)

The first step checks out this repository at the revision the caller pinned:

```yaml
- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
  with:
    repository: ${{ job.workflow_repository }}
    ref: ${{ job.workflow_sha }}
    path: baseline
    persist-credentials: false
```

GitHub documents `job.workflow_sha` as "the commit SHA of the workflow file that defines the
current job". `job.workflow_repository` is documented the same way. The contexts page gives this
exact pattern as an example of a reusable workflow checking out its own source. `job` is
available in `steps.with`. By contrast, `github.*` always describes the caller.

- A second step compares `git -C baseline rev-parse HEAD` with `job.workflow_sha` and exits 2 if
  they differ. Both values go in the report as `configurationRevision` and `workflowRevision`.
- Layout: the caller is checked out to `repo/` and this repository to `baseline/`, side by side,
  because checkout paths must be under the workspace. Checks run with `repo/` as the working
  directory. Shared configuration and `node_modules` come from `baseline/`. The repository's own
  `cspell.json`, `.markdownlint-cli2.jsonc` and `lychee.toml` come from `repo/`, with the same
  precedence as Phase 2's local runs.
- Change detection compares commits, not the working tree, so `node_modules`, caches and other
  files written during the run can never count as changes.
- Fallback, kept in reserve: a composite action referenced by SHA, which finds its files at
  `github.action_path`. It is built only if a real run contradicts the documentation.

| Caller | ai-baseline | Works? |
|---|---|---|
| Public | Public | Yes, documented |
| Private (for example ai-home) | Public | Documented as allowed. The caller's Actions settings must allow public reusable workflows. Not yet observed (step 3.7). |
| Any | Private | No. Public callers cannot reach private workflows, so ai-baseline must stay public. |
| GitHub Enterprise Server | Any | No. The `job.workflow_*` properties are not available there. |

In a private caller the run logs show that repository's file names and findings to its own
collaborators only.

## 4. Installing tools in CI

| Tool | How | Pin |
|---|---|---|
| Node 22 and npm cache | `actions/setup-node` with `node-version: "22"`, `cache: npm`, `cache-dependency-path: baseline/package-lock.json` | v7.2.0, `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` |
| cspell, `@cspell/dict-en-ca`, markdownlint-cli2 | `npm ci --ignore-scripts --no-audit --no-fund` in `baseline/` | `package-lock.json` |
| Lychee 0.24.2 | `python3 baseline/quality/install_tool.py lychee`: downloads `lychee-x86_64-unknown-linux-gnu.tar.gz` over HTTPS, checks SHA-256 `1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a`, extracts only the `lychee` member into `$RUNNER_TEMP` | `quality/config/pins.json` |
| Python | The runner's own `python3` (3.12 on ubuntu-24.04) | none |
| Lychee cache | `actions/cache/restore` before the run and `actions/cache/save` with `if: always()` after it | v6.1.0, `55cc8345863c7cc4c66a329aec7e433d2d1c52a9` |
| Report artifact | `actions/upload-artifact` with `if: always()` and `retention-days: 7` | v7.0.2, `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |

- Node and npm are set up only when spelling or Markdown has files to check. Lychee is set up
  only when links does. A pull request that changes no Markdown pays for two shallow checkouts
  and a Python plan, nothing else.
- `--ignore-scripts`: the lockfile has no package with an install script today (checked:
  `hasInstallScript` appears 0 times), so it changes nothing now. It stops a future dependency
  from running code at install time.
- Why a release asset and not `lycheeverse/lychee-action`: that action runs Lychee with its own
  arguments and output, while `check_links.py` must start Lychee itself and read its JSON. Using
  the action only as an installer would add a third-party action for a 7.6 MB download. The
  checksum is fixed in this repository, so a release asset that is later replaced fails the
  install with exit 2 instead of running. `pins.json` also holds the macOS arm64 asset and
  checksum from Phase 2, so local installs use the same pins.
- Cache safety. `npm ci` checks every package against the `integrity` hash in the lockfile, so a
  cache entry can save downloads but cannot change what is installed. The Lychee cache holds
  answers for external links, which never fail a run. GitHub scopes caches by branch: a pull
  request can read the default branch's entries, but its own entries do not reach the default
  branch, and runs from forks may not save at all. The cache key is
  `docs-quality-lychee-v1-<hash of the Lychee configuration>-<run id>-<attempt>`, restored by
  prefix. Entries are a few kilobytes, expire under GitHub's own eviction rules, and Lychee
  ignores answers older than `max_cache_age = "1d"`.

## 5. Change detection

### Base and head

| Event | Caller checkout | Base | Head | Scope |
|---|---|---|---|---|
| `pull_request` | `github.sha`, the merge commit GitHub built, `fetch-depth: 2` | the merge commit's first parent (the base branch tip it merged onto) | the merge commit | `changed` |
| anything else (`push`, `workflow_dispatch`, a caller's own schedule) | `github.sha`, `fetch-depth: 1` | none | `HEAD` | `full` |

- For pull requests this is "trusted pull request metadata" (brief 13). The merge commit and its
  parents are made by GitHub. The diff from the first parent is what the merge would change on
  the current base, and two commits of history are enough to compute it.
- `ci.py` checks that the second parent equals the event's `pull_request.head.sha`, passed in
  through an environment variable. If the commit has no second parent or the check fails, the
  plan becomes `full` and says why.
- Changed scope on `push` (with a `base` input) is left for a later minor release (decision P5).

### Rules in `detect_changes.py`

1. Each reference must start with no `-` and pass `git rev-parse --verify --quiet <ref>^{commit}`.
   A base the tool was given that does not exist exits 2. It is never treated as "no changes".
2. `git merge-base <base> <head>`. With no merge base: if `git rev-parse --is-shallow-repository`
   says the clone is shallow, exit 2 with "fetch more history (for example fetch-depth: 0)";
   otherwise exit 2 with "unrelated histories". The tool never fetches. That keeps it offline,
   testable and free of credentials, and the workflow fetches exactly what it needs.
3. `git diff --name-status -z -M <merge-base> <head>`, parsed on NUL bytes. Names with spaces, newlines, quotes or non-ASCII characters pass through unchanged.
4. Statuses: `A` added, `M` modified, `T` type change (treated as modified), `D` deleted,
   `R<score>` renamed (old and new path, plus similarity), `C<score>` copied. `U`, `X`, `B` or
   anything else unrecognized is kept as status `unknown` with its letter, and widens every
   selected check as a configuration change does (section 6), with a reason naming the letter.
5. Added line numbers come from `git diff --unified=0` between the same two commits. The
   regional preference needs them.
6. `--fallback full` (the workflow sets it) turns any error in steps 1 to 4 into a full-scope
   plan with `scopeReason` naming the error. The summary's scope line marks the plan
   `(fallback)` and gives that reason. Without the flag, as on the command line, errors exit 2.
7. "Empty" is only ever a result, never an error state. An empty change set gives a plan whose
   checks are `unchecked` with the reason "no Markdown file in scope changed", and the run exits 0. A
   `full` plan whose `paths` match no tracked file exits 2, because a full run that checks
   nothing is almost always a misconfigured `paths`.

### Plan format

The plan is printed in the log before any check runs and is uploaded with the report. This
example was produced by `detect_changes.py` for a repository with three Markdown files, after a
commit that added `docs/new page.md`, renamed `old-guide.md` to `guide.md`, deleted
`img/chart.png` and changed `cspell.json`. Commit SHAs are replaced by placeholders.

```json
{
  "schemaVersion": 1,
  "profile": "markdown",
  "scope": "changed",
  "scopeReason": "changes from the merge base eeb3cc98e1c9 to 17b8560c8016",
  "fallback": false,
  "base": "BASE_SHA", "head": "HEAD_SHA", "mergeBase": "MERGE_BASE_SHA",
  "paths": [],
  "markdownInScope": 3,
  "changes": [
    {"status": "modified", "path": "cspell.json"},
    {"status": "added", "path": "docs/new page.md"},
    {"status": "renamed", "path": "guide.md", "oldPath": "old-guide.md", "similarity": 88},
    {"status": "deleted", "path": "img/chart.png"}
  ],
  "checks": [
    {"id": "spelling", "files": ["docs/new page.md", "guide.md", "other.md"],
     "reasons": ["cspell.json changed, and is configuration that spelling reads", "changed Markdown"]},
    {"id": "markdown", "files": ["docs/new page.md", "guide.md"], "reasons": ["changed Markdown"]},
    {"id": "links", "files": ["docs/new page.md", "guide.md"],
     "reasons": ["changed Markdown", "old-guide.md was removed: inbound references",
                 "img/chart.png was removed: inbound references"],
     "localOnlyFiles": ["other.md"]}
  ],
  "skipped": [{"id": "mermaid", "reason": "not part of profile markdown"},
              {"id": "accessibility", "reason": "not part of profile markdown"}],
  "notEvaluated": {"count": 0, "paths": []},
  "addedLines": {"docs/new page.md": [[1, 3]], "guide.md": [[8, 9]]}
}
```

Files are always listed by name, so the plan says exactly what each check reads. `files` are
checked fully (links: online too, unless `external-links` is `false`). `localOnlyFiles` are
Markdown files that did not change and are checked for local targets only. `addedLines` holds
the line ranges the regional preference reads.

## 6. Impact rules for Profile A

| Change | Checks | Files |
|---|---|---|
| Markdown file added, modified, copied, type-changed, or renamed (new path) | spelling, markdown, links | that file; preference warnings on its added lines only |
| Any file deleted, or renamed away (old path) | links, local targets only | every Markdown file in `paths`: inbound references |
| `cspell.json`, `.cspell.json`, `cspell.config.*`, `cspell.yaml`, `cspell.yml`, or a file the repository's cspell configuration imports (`import`) or names in `dictionaryDefinitions`, followed through imported files | spelling | every Markdown file in `paths` |
| `.markdownlint-cli2.*`, `.markdownlint.*`, or a file one of them extends (`extends` or `config.extends`) | markdown | every Markdown file in `paths` |
| `lychee.toml`, `.lycheeignore` | links | every Markdown file in `paths`, local targets only; external links only for changed files |
| `package.json`, `package-lock.json`, anything under `.github/workflows/` (the pinned ai-baseline revision may have moved) | all three | every Markdown file in `paths`; links as in the row above |
| An unrecognized git status | all three | every Markdown file in `paths`; links as in the `lychee.toml` row |
| A detection error under `--fallback full` | all three | a `full` plan: every Markdown file in `paths`, external links included |
| Any other file | none | counted under "changed, not evaluated by this profile" |

- Inbound references are found by running the links check, local targets only, over every
  Markdown file. That is exact for local links and costs no network requests, so no reference
  map is needed (brief 13: no dependency graph for simple repositories).
- The plan's step 3.2 said "an unknown path widens to the conservative scope". For a Markdown
  profile, almost every path in a code repository is unknown, so that rule would make every pull
  request a full run. The table instead lists every file the three tools read. Other files cannot
  change a Markdown result, except as link targets, which the deletion row covers. This is
  decision P4.
- In ai-baseline itself (the calling repository is the workflow's own repository), a change under
  `quality/config/` or `quality/dictionaries/`, or to a `.py` file directly in `quality/`, widens
  all three checks with the reason "is part of the checks themselves". Tests, fixtures and
  documentation under `quality/` do not. In any other repository these paths mean nothing special.

## 7. Report

### Statuses

| Status | Meaning | Exit code | Summary section |
|---|---|---|---|
| `error` | The check could not run, or its output did not add up | 2 | Could not run |
| `failed` | At least one confirmed defect | 1 | Failed |
| `unverified` | No defect, but at least one item it tried got no verdict: 401, 403, 429, 5xx, timeout, network error or an unclassified link | 0 | Unverified |
| `warning` | No defect and nothing unverified, but a warning: a regional preference on an added line, a redirect, a 404 or 410 to confirm | 0 | Warnings |
| `passed` | Ran on at least one file and every item got a clean verdict | 0 | Passed, with the file count |
| `unchecked` | Selected and able to run, but nothing was in scope | 0 | Not run, with the reason |
| `skipped` | Not run: not selected by `checks`, not in the profile, or an optional tool missing (locally only; in CI every selected tool is required) | 0, or 2 when required | Not run, with the reason |

Precedence within a check: error, failed, unverified, warning, passed. `warning` and `unverified`
are new: Phase 2 printed "passed" with a count of warnings. This changes `run.py`'s text output,
but not its exit codes (decision P7). Links that were never requested (offline, excluded,
`mailto:`) remain counted as skipped items inside the links check and are never folded into
passed.

### JSON report (`report.json` in the artifact)

```json
{
  "schemaVersion": 1,
  "repository": "OWNER/REPO", "commit": "HEAD_SHA", "event": "pull_request",
  "workflowRevision": "JOB_WORKFLOW_SHA", "configurationRevision": "JOB_WORKFLOW_SHA",
  "profile": "markdown", "locale": "en-CA", "localeSource": "repository cspell.json",
  "startedAt": "2026-12-11T15:04:05Z", "finishedAt": "2026-12-11T15:04:41Z",
  "tools": {"python": "3.12.3", "node": "22.21.1", "cspell": "10.7.0",
            "markdownlint-cli2": "0.24.2", "lychee": "lychee 0.24.2"},
  "scope": {"type": "changed", "reason": "...", "changedFiles": 4, "markdownFilesChecked": 2,
            "notEvaluated": 0, "fallback": false},
  "checks": [
    {"id": "spelling", "status": "warning", "files": 2, "failures": 0, "warnings": 1, "seconds": 3.1},
    {"id": "links", "status": "unverified", "files": 2, "localOnlyFiles": 41, "failures": 0,
     "warnings": 0, "unverified": 1, "skippedItems": 3, "fromCache": 5, "seconds": 9.8},
    {"id": "mermaid", "status": "skipped", "reason": "not part of profile markdown (Phase 4)"}
  ],
  "findings": [
    {"check": "links", "path": "guide.md", "line": 12, "rule": "restricted", "severity": "unverified",
     "target": "https://example.org/private", "status": "403", "fromCache": false,
     "action": "Open the link in a browser. If it works for people, leave it."}
  ],
  "cache": {"npm": "hit", "lychee": "restored"},
  "limitations": ["Unchanged files were not checked for spelling or structure.",
                  "Links in unchanged files were checked for local targets only."],
  "exitCode": 0
}
```

Findings carry the word, rule ID or link target, never the source line or the document. Paths
are repository-relative.

### Job summary

```text
Documentation quality: no failures; 1 link unverified, 1 warning
Profile markdown, locale en-CA (repository cspell.json), ai-baseline 04a3366
Scope: pull request, 4 changed files, 2 Markdown files checked

Unverified
- Links: guide.md:12 https://example.org/private (403, restricted)
Warnings
- Spelling: guide.md:30 "color" (American spelling on an added line)
Passed
- Markdown structure: 2 files
Not run
- Mermaid: not part of profile markdown
Not evaluated
- 41 unchanged Markdown files: spelling and structure (links: local targets only)
- Manual review: wording, rendered pages, accessibility
```

- The summary lists up to 50 findings per check; the rest are in the JSON report.
- File names and words from the repository are written inside code spans, with backticks and
  line breaks escaped, because a pull request controls those names.

## 8. Workflow security

| Rule | How it is enforced |
|---|---|
| Third-party actions pinned to a full SHA, with the release in a comment | `test_workflows.py` checks every `uses:` |
| Least privilege | Only `contents: read` anywhere; the test rejects any other permission or `write` |
| No `pull_request_target` or `workflow_run` | The test rejects both triggers |
| No event field or input in shell | Every `${{ }}` value reaches a script through `env:`. The test rejects `${{` inside any `run:` block |
| Inputs validated | `ci.py` allowlists, with tests for each rejection |
| No secrets | No `secrets` key or `secrets.` reference. The test checks both |
| Checkout credentials not kept | `persist-credentials: false` on both checkouts, tested |
| Tool output cannot issue workflow commands | `ci.py` prints `::stop-commands::<random token>` before tool output and resumes afterward. A file named `::set-output ...` then stays text. Outputs go to `$GITHUB_OUTPUT` with values from fixed sets only |
| No unverified downloads | Lychee's SHA-256 is fixed in `pins.json`. A mismatch deletes the file and exits 2 |
| No repository writes, no schedule | No write permission exists. The test rejects `schedule` in this repository's workflows (D9) |

YAML syntax and expressions: see decision P3 (actionlint).

## 9. ai-baseline's own pull request checks

Recommended: yes. `.github/workflows/ci.yml`, triggered by `pull_request` and `workflow_dispatch`
only: no `push` and no schedule (D9). It uses `contents: read` and workflow-level concurrency
`ci-${{ github.ref }}` with `cancel-in-progress`.

- Job `tests`, ubuntu-24.04, 15 minutes. `actions/setup-python` (v7.1.0,
  `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`) with Python 3.9, the floor (D5). Then setup-node,
  `npm ci --ignore-scripts`, Lychee (and actionlint if P3 is approved) through `install_tool.py`,
  then `QUALITY_REQUIRE_TOOLS=1 python -m unittest discover -s quality/tests -t .`. GitHub's
  runners allow local ports, so the local-server link test (Phase 2 open item 7) runs here for
  the first time. With `QUALITY_REQUIRE_TOOLS=1` it fails rather than skips.
- Job `docs`: `uses: ./.github/workflows/docs-quality.yml` with `profile: markdown` and
  `locale: en-US`. A pull request therefore runs its own version of the workflow, and the log
  shows whether `job.workflow_sha` resolves for a local call.
- Cost estimate: the suite takes 43 seconds locally on Python 3.9 and 3.15 (134 tests, 3 skipped
  without Lychee). Expect about 2 to 3 runner minutes per push to a pull request. Measured in
  step 3.7.

## 10. Tests for Stop 2

Tests are written before the code. Each red run is kept as evidence in the shared notes folder,
and tests and code are committed together so `main`'s history stays green.

- `test_detect_changes.py`, in temporary repositories:
  - added, modified, deleted, renamed and copied files, and a type change;
  - names with spaces, a newline, quotes and non-ASCII characters;
  - an empty change set (empty, exit 0, not an error);
  - a missing base, a base that is a blob, a base starting with `-` (exit 2);
  - a shallow clone without the merge base (exit 2, says to fetch);
  - `--fallback full` for each of those;
  - the merge-commit parent check and its fallback;
  - a full scope whose `paths` match nothing (exit 2).
- `test_impact.py`: one table-driven case per row in section 6, plus `paths` include and exclude.
- `test_report.py`:
  - status precedence;
  - an error never exits 0;
  - skipped and unchecked never appear under Passed;
  - unverified stays separate from warnings;
  - the summary escapes hostile file names;
  - findings carry no source line;
  - tool versions and timestamps are present.
- `test_install_tool.py`, offline with a generated archive:
  - a matching checksum installs;
  - a mismatch exits 2 and leaves no file;
  - an archive member with `..` or an absolute path is rejected;
  - an unsupported platform exits 2 with a hint;
  - `pins.json` holds only `https://` URLs and 64-hex digests.
- `test_ci.py`: each input accepted and rejected; base and head per event; `stop-commands`
  wrapping; `$GITHUB_OUTPUT` holds fixed values only.
- `test_workflows.py`:
  - the rules in section 8;
  - every input has a description and type, and matches the table in `quality/README.md`;
  - the D4 checkout step is present;
  - `timeout-minutes` is set;
  - actionlint runs if P3 is approved: skipped when it is missing, a failure under
    `QUALITY_REQUIRE_TOOLS=1`.
  - Without a YAML parser in the standard library, these structural tests use a small reader
    limited to the block style the workflows use. It fails on anything outside that style, so it
    cannot silently misread a file.
- Existing `test_run.py` cases are updated for `warning`, `unverified` and `--plan`.

## 11. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| P1 | The interface in section 2: inputs, outputs, `contents: read`, exit codes, `profile` required | Approve as written |
| P2 | Installing Lychee in CI | Pinned release asset with a SHA-256 kept in this repository, through a standard-library installer. Not `lychee-action`. |
| P3 | actionlint 1.7.12 as a new tool for workflow syntax, expressions and schema: release asset `actionlint_1.7.12_linux_amd64.tar.gz`, SHA-256 `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8`, through the same installer | Approve. Without it, YAML syntax is checked only by GitHub when the workflow first runs; the structural tests still run. (`js-yaml` is already installed, but only as a dependency of markdownlint-cli2, so it is not proposed.) |
| P4 | Narrow "unknown path widens to full" to the list of files the tools read (section 6) | Approve |
| P5 | Changed scope only for `pull_request` in this release; every other event is `full` | Approve; add a `base` input later if a caller needs it |
| P6 | ai-baseline's own `ci.yml` as in section 9, which also confirms D9 (no schedule anywhere) | Approve |
| P7 | `warning` and `unverified` added to `run.py`'s text statuses; exit codes unchanged | Approve |
| P8 | Release number | 1.1.0: new files and new optional behavior, no breaking change |

After Stop 2, nothing runs on GitHub until the owner pushes. Pushing the branch starts `ci.yml`
on its pull request. Later stops, unchanged from the plan, need the owner each time:

- 3.5: a reference caller in a public test repository, including a deliberately failing run;
- 3.6: ai-home's pull-request-only job at a reviewed SHA;
- 3.7: measurements.

## 12. Not verified yet

- How `job.workflow_sha` behaves in a real run, both for a local `./` call and from another
  repository (first seen in the `docs` job, then in step 3.5).
- That the automatic token of a private caller can check out this public repository (step 3.6),
  and whether the caller's "allowed actions" setting also governs the actions inside the called
  workflow.
- Whether job outputs are still set when the called job fails. GitHub does not say. The summary
  and the artifact do not depend on it.
- That setup-python still offers 3.9 for ubuntu-24.04 (3.9 is past its end of life).
- The Linux Lychee and actionlint digests were read from GitHub's release metadata, not
  recomputed here. The installer fails closed if either is wrong. The two macOS arm64 assets
  were installed through `install_tool.py` on 2026-12-11 and matched their pins.
- The action SHAs were resolved from the GitHub API, tag to commit, on 2026-12-11.
- actionlint cannot check D4. Version 1.7.12, and its main branch on 2026-12-11, does not know
  `job.workflow_repository` or `job.workflow_sha`, so `test_workflows.py` ignores exactly those
  two messages. Only a real run shows that the D4 checkout works.

Found while building, and handled:

- The sandbox's proxy cut one download short, and Python's `http.client` returned the short body
  without an error. The installer refused it but blamed the checksum. It now compares the body
  with `Content-Length`, retries up to three times and reports an incomplete download.

## Sources

Read on 2026-12-11.

- GitHub contexts reference: `job.workflow_sha`, `job.workflow_repository`, the self-checkout
  example and the context availability table.
  <https://docs.github.com/en/actions/reference/workflows-and-actions/contexts>
- GitHub reusable workflows reference: access by repository visibility, permissions that "can be
  only downgraded", the concurrency warning, and the keywords allowed on a calling job.
  <https://docs.github.com/en/actions/reference/workflows-and-actions/reusable-workflows>
- GitHub workflow syntax: `workflow_call` input types (`boolean`, `number`, `string`) and outputs.
  <https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax>
- READMEs and release notes:
  - `actions/checkout` v7.0.1 (v7 refuses fork pull request code under `pull_request_target`
    unless told otherwise);
  - `actions/setup-node` v7.2.0;
  - `actions/cache` v6.1.0, including the `restore` and `save` READMEs;
  - `actions/upload-artifact` v7.0.2.
- GitHub REST API:
  - release tags and commit SHAs for the five actions;
  - release asset digests for `lycheeverse/lychee` `lychee-v0.24.2`, still the latest release,
    and actionlint v1.7.12.
- `package-lock.json` in this repository: no `hasInstallScript` entries; `engines.node` is
  `>=22.18.0`.
