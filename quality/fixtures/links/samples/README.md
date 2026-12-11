# Lychee report samples

These JSON files are inputs to the tests of `quality/check_links.py`. They exist so the
classification can be tested without a network. Read the two folders differently.

## recorded/

Written by real Lychee 0.24.2 runs (`--format json`) on 2026-12-11. Only one change was made:
the absolute path of the checkout was replaced by `/repo`.

- `offline-fixtures.json`: `lychee --config quality/config/lychee/lychee.toml --offline -v` over the
  Markdown files in `quality/fixtures/links/markdown/` (all except `target.md`).
  Covers a missing file, a missing image, missing anchors in this file and in another file,
  a URL that cannot be parsed, and web, mail and phone links skipped because of `--offline`.
  It also shows the shape of a successful link: `{"text": "200 OK", "code": 200}`.
- `offline-fixtures-terse.json`: the same run without `-v`. Lychee then leaves `success_map` empty
  and sets `detailed_stats` to false, and it also left `redirect_map` empty for the one redirect
  in the network-error run below. The adapter passes `-v` so that redirects and successes are listed.
- `sandbox-network-errors.json`: a run with network access on the machine where the checks were
  written, which sat behind a filtering proxy. Every external request failed with a "Network error"
  instead of an HTTP status, so this file records the shape of a network error and of a redirect
  chain that ended in one. It was run without `-v`. It does not show how Lychee reports a 404,
  because that run could not observe one.

## synthesized/

Written by hand to follow the structure seen in the recorded files. **These are not observations.**
`http-statuses.json` stands in for HTTP 404, 410, 401, 403, 429, 5xx, a timeout and two redirects,
which could not be recorded. The `code` field is confirmed for successful links by the recorded
file above, but its use for rejected statuses, the wording of `status.text` for them, and the
layout of `redirect_map` and `timeout_map` entries are assumptions about Lychee. Every file in this folder carries a `_provenance` key that says so, and
a test fails if a file here lacks it or a recorded file has it.

To replace the assumptions with observations, run Lychee on a network that allows direct HTTPS
requests, against a page that links to URLs which answer with each status, and save the JSON.
For example (replace the host with one you control):

```text
lychee --no-progress --format json --max-retries 0 --timeout 5 --cache=false page.md > observed.json
```

SPDX-FileCopyrightText: 2026 CivicActions\
SPDX-License-Identifier: CC0-1.0
