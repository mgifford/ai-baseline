# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Results of a run as a JSON report and as a Markdown job summary.

Statuses (quality/docs/phase-3-design.md, section 7), worst first:

| Status     | Meaning                                                                  | Exit code |
| error      | the check could not run, or its output did not add up                    | 2         |
| failed     | at least one confirmed defect                                            | 1         |
| unverified | no defect, but at least one item it tried got no verdict                 | 0         |
| warning    | no defect, nothing unverified, at least one warning                      | 0         |
| passed     | ran on at least one file, and every item got a clean verdict             | 0         |
| unchecked  | selected and able to run, but nothing was in scope                       | 0         |
| skipped    | not run: not selected, not in the profile, or an optional tool missing   | 0         |

A finding carries a path, a line, a rule and the word, link target or rule message it is about,
never the source line. Text that came from the repository is put in code spans in the summary,
with a fence longer than any run of backticks inside, so a file name cannot add a heading, a
link or HTML.
"""
import re

from quality import check_links

SCHEMA_VERSION = 1
ORDER = ("error", "failed", "unverified", "warning", "passed", "unchecked", "skipped")
LABELS = {"spelling": "Spelling", "markdown": "Markdown structure", "links": "Links",
          "mermaid": "Mermaid diagrams", "accessibility": "Rendered accessibility"}
SECTIONS = (("Could not run", ("error",)), ("Failed", ("failed",)), ("Unverified", ("unverified",)),
            ("Warnings", ("warning",)), ("Passed", ("passed",)), ("Not run", ("unchecked", "skipped")))
HEADLINES = {"error": "could not run", "failed": "failed", "unverified": "no failures; some results unverified",
             "warning": "passed with warnings", "passed": "passed", "unchecked": "nothing to check",
             "skipped": "nothing was run"}
WARNING_LINK_CLASSES = ("not-found", "redirect", "redirect-temporary")
MAX_SUMMARY_FINDINGS = 50
CONTEXT = re.compile(r"\s*\[Context: .*\]\s*$")
MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()<>#+!|~])")


def status_for(failures, unverified, warnings, checked):
    if failures:
        return "failed"
    if not checked:
        return "unchecked"
    if unverified:
        return "unverified"
    return "warning" if warnings else "passed"


def overall(statuses):
    """The worst status. A run where nothing ran is "unchecked", or "skipped" if every check was skipped."""
    for status in ORDER[:5]:
        if status in statuses:
            return status
    return "skipped" if statuses and all(s == "skipped" for s in statuses) else "unchecked"


def exit_code(statuses):
    if "error" in statuses:
        return 2
    return 1 if "failed" in statuses else 0


def link_severity(classification):
    """fail, warning or unverified, for one of check_links.CLASSES."""
    if check_links.CLASSES[classification][0] == "fail":
        return "fail"
    return "warning" if classification in WARNING_LINK_CLASSES else "unverified"


def finding(check, path, line, column, rule, severity, **extra):
    entry = {"check": check, "path": path, "line": line, "column": column, "rule": rule, "severity": severity}
    entry.update(extra)
    return entry


def spelling_findings(result):
    return [finding("spelling", f.path, f.row, f.col, "misspelling" if f.kind == "misspelling" else "regional-preference",
                    "fail" if f.kind == "misspelling" else "warning", word=f.word, lineChanged=f.line_changed)
            for f in result.findings]


def markdown_findings(result):
    return [finding("markdown", f.path, f.row, f.col, "%s/%s" % (f.rule, f.name), "fail",
                    message=CONTEXT.sub("", f.message), lineChanged=f.line_changed)
            for f in result.findings]


def link_findings(result):
    found = []
    for f in result.findings:
        _, action, limitation = check_links.CLASSES[f.classification]
        status = str(f.code) if f.code else f.status[:120]
        found.append(finding("links", f.source, f.line, f.column, f.classification, link_severity(f.classification),
                             target=f.target, status=status, fromCache=f.from_cache, redirectTo=f.redirect_to,
                             action=action, limitation=limitation, lineChanged=f.line_changed))
    return found


def build(checks, meta):
    """The JSON report. checks: one dict per check with id, status and counts, and a findings list."""
    statuses = [c["status"] for c in checks]
    findings = [f for c in checks for f in c.get("findings", [])]
    document = {"schemaVersion": SCHEMA_VERSION}
    for key in ("repository", "commit", "event", "workflowRevision", "configurationRevision", "profile", "locale",
                "localeSource", "startedAt", "finishedAt", "tools", "scope"):
        document[key] = meta.get(key)
    document.update(result=overall(statuses), exitCode=exit_code(statuses),
                    checks=[{k: v for k, v in c.items() if k != "findings"} for c in checks],
                    findings=findings, limitations=list(meta.get("limitations", [])))
    return document


def code_span(text):
    """Text as an inline code span that nothing inside can close."""
    text = str(text).replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    if text.startswith("`") or text.endswith("`"):
        text = " %s " % text
    return fence + text + fence


def plain(text):
    """Tool text with Markdown punctuation escaped and line breaks flattened."""
    return MARKDOWN_SPECIAL.sub(r"\\\1", " ".join(str(text).split()))


def _counts(entry):
    parts = []
    if entry.get("files"):
        parts.append("%d file(s)" % entry["files"])
    if entry.get("localOnlyFiles"):
        parts.append("%d more for local targets only" % entry["localOnlyFiles"])
    for key, label in (("failures", "failure(s)"), ("unverified", "unverified"), ("warnings", "warning(s)"),
                       ("skippedItems", "skipped item(s)"), ("fromCache", "from cache")):
        if entry.get(key):
            parts.append("%d %s" % (entry[key], label))
    return ", ".join(parts)


def _finding_line(f):
    where = "%s:%d" % (code_span(f["path"]), f["line"])
    if f["check"] == "spelling":
        what = "%s %s" % (f["rule"], code_span(f["word"]))
    elif f["check"] == "links":
        what = "%s %s (%s)" % (f["rule"], code_span(f["target"]), plain(f["status"]))
    else:
        what = "%s %s" % (f["rule"], plain(f.get("message", "")))
    return "  - %s %s: %s" % (f["severity"], where, what)


def summary(document):
    """The job summary, in Markdown, from a report built by build()."""
    scope = document.get("scope") or {}
    revision = (document.get("configurationRevision") or "")[:7] or "unknown"
    lines = ["## Documentation quality: %s" % HEADLINES[document["result"]], "",
             "Profile %s, locale %s (%s), ai-baseline %s" % (
                 code_span(document.get("profile")), code_span(document.get("locale")),
                 plain(document.get("localeSource") or "default"), code_span(revision)),
             "",
             "Scope: %s%s. %s" % (plain(scope.get("type", "unknown")), " (fallback)" if scope.get("fallback") else "",
                                  plain(scope.get("reason", ""))),
             ""]
    by_check = {}
    for f in document["findings"]:
        by_check.setdefault(f["check"], []).append(f)
    for title, statuses in SECTIONS:
        members = [c for c in document["checks"] if c["status"] in statuses]
        if not members:
            continue
        lines += ["### " + title, ""]
        for c in members:
            label = LABELS.get(c["id"], c["id"])
            detail = plain(c["reason"]) if c.get("reason") and c["status"] in ("error", "unchecked", "skipped") \
                else _counts(c)
            lines.append("- **%s**: %s" % (label, detail or "no details"))
            found = by_check.get(c["id"], [])
            lines += [_finding_line(f) for f in found[:MAX_SUMMARY_FINDINGS]]
            if len(found) > MAX_SUMMARY_FINDINGS:
                lines.append("  - %d more in the JSON report" % (len(found) - MAX_SUMMARY_FINDINGS))
        lines.append("")
    lines += ["### Not evaluated", ""] + ["- " + plain(item) for item in document.get("limitations", [])] + [""]
    return "\n".join(lines)
