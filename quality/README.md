# Quality checks

Optional checks for the Markdown in this repository, and configuration files that other
repositories can copy. Nothing here is needed to read or use the documents.

## What runs

`python3 quality/run.py --profile markdown` runs three checks on Markdown files and gives one exit code.

| Check | Tool | Fails on | Reports without failing | Needs |
|---|---|---|---|---|
| Spelling | `cspell` | A word the dictionary for the repository's locale does not know, in any file checked | An American spelling on a line added since the base, in an en-CA repository | `npm ci` |
| Markdown structure | `markdownlint-cli2` | Any finding from the shared baseline: heading order, list and table structure, code fences, image alternate text missing, raw HTML outside a short allowlist | Nothing | `npm ci` |
| Links | `lychee` | A local file or image that does not exist, a `#heading` anchor that does not exist, an address that cannot be parsed | Everything about other sites: 404 or 410, 401 or 403, 429, 5xx, timeouts, network errors, redirects | The `lychee` program |

Spelling and Markdown structure are required. Links is optional, because Lychee is a separate
program that `npm ci` does not install. Prose style is not part of this profile: no prose linter
was needed, because the regional preference is done by `cspell`.

## Run it

```bash
npm ci
python3 quality/run.py --profile markdown --changed-from origin/main
python3 quality/run.py --profile markdown README.md CONTRIBUTING.md
python3 quality/run.py --profile markdown --print-config
```

Run it from the root of the repository to check. `--changed-from BASE` checks the Markdown files
that differ from the merge base of `BASE` and `HEAD`, including uncommitted and new files.
`--print-config` prints the tool versions, the locale and where it came from, the configuration
files that would be read and whether each is shared or the repository's own, and which word
lists are on. It runs no check.

Other options: `--locale en-CA|en-US|en-GB`, `--preference added|all|off`, `--offline` (links:
local targets only), `--require spelling,markdown,links` (a missing tool becomes an error). The
environment variable `QUALITY_REQUIRE_TOOLS=1` does the same for every check, and makes a test
that needs a missing tool fail instead of skip. Use it in continuous integration.

For continuous integration, `python3 quality/detect_changes.py --base BASE --output plan.json`
writes a plan: which files each check reads, and why. `python3 quality/run.py --profile markdown
--plan plan.json --report report.json --summary summary.md` then runs exactly that plan and
writes a JSON report and a Markdown summary. The reusable workflow below does both.

Each check also runs alone: `python3 -m quality.check_spelling`, `python3 -m quality.check_links`.
The checks never write to the files they check, and no command line is read from a configuration file. Online link runs write Lychee's cache file, `.lycheecache`, in the directory you run from, so add it to the repository's `.gitignore` (this one does). Offline runs write nothing.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | No check found a failure. Reports and warnings do not fail. |
| 1 | At least one check found a failure. |
| 2 | At least one check could not run: a required tool is missing, a tool broke or gave a report that does not add up, the base reference does not exist, or the arguments are wrong. An error outranks a failure. |

A check that did not run is never reported as passed. The summary gives each check one status:
`passed`, `warning` (only findings that do not fail: the regional preference, or a link that
answered 404 or 410 or redirects), `unverified` (links to other sites that could not be confirmed either way, such as a
401, 429 or timeout), `failed`, `error`, `skipped` (an optional tool is not installed or the
check is not selected) or `unchecked` (nothing was left to check, for example because no
Markdown file changed or the repository's own configuration excludes every file named).
`warning` and `unverified` do not change the exit code.

## Locale and the regional preference

The locale comes from `--locale`, else the `language` in the repository's `cspell.json`, else en-US.
A misspelling fails for every locale. The regional preference exists only for en-CA: the
`en-CA` dictionary accepts both the American and the British spelling of a word such as
`color`, so it cannot tell which one a Canadian document should use. `quality/config/cspell/prefer-en-CA.json` lists American spellings
(`behavior`, `center`, `color`, `favor`, `honor`, `neighbor`, `theater` and their forms) and a
second pass reports them as warnings, on added lines only. It skips code spans, fenced code,
block quotations, identifiers, URLs, email addresses and HTML tags.

The list leaves out `catalog`, `dialog`, `gray`, `license`, `meter` and `program`, which are
correct in Canadian English or differ by meaning, and `fiber` and `liter`, which the en-CA
dictionary already rejects. The en-CA dictionary is also narrower than en-US: it did not know
some tool and acronym names that en-US knows, which is why the shared word lists exist.

Word lists live in `quality/dictionaries/` and are off until a repository names them in the
`dictionaries` setting of its `cspell.json`: `baseline-accessibility`, `baseline-ai-ml`,
`baseline-government` and `baseline-open-source`. Lists for sustainability and for Drupal and
the web are not written yet, because no word needing them has been seen.

## Links

Lychee reads the configuration in `lychee.toml` at the root of the repository, else the shared
`quality/config/lychee/lychee.toml`. Lychee cannot extend another file, so a repository copies
the shared one and adds its own exclusions at the end.

| Class | Meaning | Result |
|---|---|---|
| `broken-internal-target` | A local file or image does not exist | Fails |
| `broken-internal-anchor` | A `#heading` anchor does not exist in the file | Fails |
| `invalid-url` | The address cannot be parsed | Fails |
| `not-found` | 404 or 410 from another site | Report: confirm in a browser |
| `restricted` | 401 or 403 | Report: not verified |
| `rate-limited` | 429 | Report: run again later |
| `unavailable` | 5xx | Report: run again later |
| `timeout` | No answer in time | Report: not verified |
| `network-error` | The request failed before any HTTP status | Report: not verified |
| `http-error`, `unclassified` | A status this check does not sort | Report: not verified |
| `redirect`, `redirect-temporary` | The link works through a redirect | Report: update the link, or confirm a temporary one |

Each finding carries the source file and line, the target, the status Lychee saw, the time of
the run, whether the answer came from Lychee's cache, a suggested action and what the check
could not establish. `python3 -m quality.check_links --format json` prints all of it. Links that
were not requested (everything under `--offline`, plus any link that Lychee excludes) are counted
as skipped, by scheme, in every summary.

Anchors are checked because the shared configuration sets `include_fragments = "anchor-only"`.
Lychee's default does not check them, and a missing anchor then passes silently.

### Lychee version

Written and tested with Lychee 0.24.2. The asset used on macOS with Apple silicon was
`lychee-aarch64-apple-darwin.tar.gz`, SHA-256
`c9d3740ea2d891854d37116c9fba840f37b6e7c89d330e7db84ac333631c4977`. That value matched the
digest on the GitHub release, the checksum file published next to the asset and a local
computation. All three come from the same release, so the match shows the download was not
corrupted and does not show the release is trustworthy.

`quality/config/pins.json` pins that version and the SHA-256 of the assets for macOS on Apple
silicon and for x86_64 Linux, which the reusable workflow uses.
`python3 quality/install_tool.py lychee --dest DIR` downloads the asset for this machine,
refuses it unless the SHA-256 matches, extracts only the `lychee` program into `DIR` and checks
that it reports the pinned version. Put `DIR` on `PATH` yourself. For another platform, take the
asset from the Lychee release page and compare it with the checksum published there.

## What the checks cannot tell you

- Spelling cannot tell whether a correctly spelled word is the right word.
- The regional preference is a list of regular expressions over the text, not a Markdown
  parser. Indented code blocks, names written with hyphens such as `background-color`, bare file
  names and product names are not exempt unless the author puts them in a code span or the
  repository adds an `ignoreRegExpList` entry.
- Markdown structure cannot judge whether alternate text is good or a heading is meaningful, and
  it does not parse Mermaid, so a broken diagram passes. A repository's own `ignores` setting
  skips a named file, and `markdownlint-cli2` still counts it, so those exclusions are not reported.
  Spelling and links do report their exclusions.
- The baseline turns off MD060 (table pipe spacing). It checks only how the pipes are written in the source, not the table that is shown.
- A 404 can be temporary or can be sent only to automated requests. A 401 or 403 usually means
  the check was refused. None of these proves a link is good or bad.
- Anchors are matched with Lychee's own rules, which can differ from the site that renders the page.

## Reusable workflow

`.github/workflows/docs-quality.yml` runs the same checks in GitHub Actions for any repository.
Call it from a job that grants `contents: read`, pinned to a full commit SHA of this repository.
`quality/examples/docs-quality-caller.yml` is a caller to copy.

```yaml
jobs:
  docs:
    uses: mgifford/ai-baseline/.github/workflows/docs-quality.yml@<40-character SHA>
    permissions:
      contents: read
    with:
      profile: markdown
```

| Input | Type | Required | Default | Accepted values |
|---|---|---|---|---|
| `profile` | string | yes | none | `markdown` |
| `locale` | string | no | `""`: the `language` in the repository's `cspell.json`, else `en-US` | `en-CA`, `en-US`, `en-GB` |
| `checks` | string | no | `""`: every check in the profile | comma-separated subset of `spelling`, `markdown`, `links` |
| `paths` | string | no | `""`: every tracked `.md` file | one glob per line; a line starting with `!` excludes |
| `external-links` | boolean | no | `true` | `false` checks local files and anchors only |
| `report-name` | string | no | `docs-quality-report` | 1 to 64 of `A-Z a-z 0-9 . _ -`, unique within the run |
| `timeout-minutes` | number | no | `15` | 1 to 60 |

| Output | Values |
|---|---|
| `result` | The worst status in the run: `error`, `failed`, `unverified`, `warning`, `passed`, or `unchecked` if no check had anything to check |
| `exit-code` | `0`, `1` or `2`, as in [Exit codes](#exit-codes) |
| `scope` | `changed` or `full` |
| `report-name` | The artifact name used |

- On `pull_request`, only what the pull request changes is checked: changed Markdown files, and
  every file in scope when a configuration file the checks read has changed. Any other event
  checks every Markdown file in scope. The job summary and the `scope` output say which, and why.
- In `paths`, `*` matches within one directory, `**` across directories and `?` one character.
  `[`, `{`, `..` and a leading `/` are refused rather than ignored.
- The job summary lists each check's status and up to 50 findings per check. The artifact holds
  `report.json`, `summary.md` and `plan.json` for 7 days.
- The workflow checks out this repository at the commit you pinned (`job.workflow_sha`) and
  reads its shared configuration from there. Your repository's own `cspell.json`,
  `.markdownlint-cli2.jsonc` and `lychee.toml` take precedence, as they do in a local run.
- It never writes to your repository, comments on pull requests, reads secrets or runs on a
  schedule. A private repository can call it if its Actions settings allow public reusable workflows.
- Lychee and actionlint are installed by `quality/install_tool.py` from the release assets named
  in `quality/config/pins.json`, and refused unless their SHA-256 matches the pin.

## Reuse in another repository

Copy what you need and keep the SPDX lines.

- `quality/config/lychee/lychee.toml`: copy to the repository root as `lychee.toml`.
- `quality/config/markdownlint/baseline.jsonc`: reference it from `.markdownlint-cli2.jsonc` with
  `{"config": {"extends": "<path>/baseline.jsonc"}}`.
- `quality/config/cspell/*.json` and `quality/dictionaries/*.txt`: keep their relative paths,
  and import the locale file from your own `cspell.json` with `"import"`. The locale files for en-CA import
  `@cspell/dict-en-ca`, so that package must be a dependency of the repository. This has been
  tested only inside this repository, not yet in another one.

## Licenses

The Python code under `quality/` is `AGPL-3.0-or-later`. Files that other repositories copy
(the configuration files, the word lists and the fixtures) carry `SPDX-License-Identifier: CC0-1.0`
and are dedicated to the public domain (`LICENSES/CC0-1.0.txt`). `@cspell/dict-en-ca` is
LGPL-3.0 and is used as a pinned dependency, never copied into this repository.

## Tests

```bash
python3 -m unittest discover -s quality/tests -t .
```

The tests need only the Python standard library, version 3.9 or later, plus the tools above.
The workflow tests also run actionlint 1.7.12 if it is installed
(`python3 quality/install_tool.py actionlint --dest DIR`).
A test that needs a tool that is not installed is skipped and says why. The link test that
starts a local web server needs a machine that lets a program listen on a local port and is
skipped where it does not.

The fixtures under `quality/fixtures/` hold deliberately misspelled or broken documents. The
repository's own `cspell.json`, `.markdownlint-cli2.jsonc` and `lychee.toml` exclude them.
`quality/fixtures/links/samples/README.md` says which Lychee reports were recorded from real
runs and which were written by hand.
