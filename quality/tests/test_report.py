# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 3.3: the JSON report and the job summary (quality/docs/phase-3-design.md, section 7).

The rules under test: an infrastructure error never exits 0; a check that did not run never
appears under Passed; unverified results stay apart from warnings; findings carry no source
line; repository text in the summary cannot break out of its code span.
"""
import json
import unittest

from quality import check_links, check_markdown, check_spelling, report


def check(name, status, **extra):
    entry = {"id": name, "status": status, "files": extra.pop("files", 1), "failures": 0, "warnings": 0,
             "unverified": 0, "findings": []}
    entry.update(extra)
    return entry


META = {"repository": "owner/repo", "commit": "a" * 40, "event": "pull_request", "workflowRevision": "b" * 40,
        "configurationRevision": "b" * 40, "profile": "markdown", "locale": "en-CA",
        "localeSource": "from the repository's cspell file", "startedAt": "2026-12-11T15:04:05Z",
        "finishedAt": "2026-12-11T15:04:41Z", "tools": {"python": "3.12.3", "lychee": "lychee 0.24.2"},
        "scope": {"type": "changed", "reason": "changes from the merge base", "changedFiles": 2,
                  "markdownFilesChecked": 1, "notEvaluated": 0, "fallback": False},
        "limitations": ["Unchanged files were not checked for spelling or structure."]}


def section(summary, title):
    """The lines under one ### heading of the summary, up to the next heading."""
    lines, inside = [], False
    for line in summary.splitlines():
        if line.startswith("### "):
            inside = line == "### " + title
            continue
        if inside and line.strip():
            lines.append(line)
    return "\n".join(lines)


class Statuses(unittest.TestCase):
    def test_status_precedence_within_a_check(self):
        self.assertEqual(report.status_for(failures=1, unverified=1, warnings=1, checked=1), "failed")
        self.assertEqual(report.status_for(failures=0, unverified=1, warnings=1, checked=1), "unverified")
        self.assertEqual(report.status_for(failures=0, unverified=0, warnings=1, checked=1), "warning")
        self.assertEqual(report.status_for(failures=0, unverified=0, warnings=0, checked=1), "passed")
        self.assertEqual(report.status_for(failures=0, unverified=0, warnings=0, checked=0), "unchecked")

    def test_the_overall_result_is_the_worst_status(self):
        self.assertEqual(report.overall(["passed", "error", "failed"]), "error")
        self.assertEqual(report.overall(["passed", "warning", "unverified"]), "unverified")
        self.assertEqual(report.overall(["passed", "skipped"]), "passed")
        self.assertEqual(report.overall(["unchecked", "skipped"]), "unchecked")

    def test_an_error_never_exits_0_and_outranks_a_failure(self):
        self.assertEqual(report.exit_code(["error"]), 2)
        self.assertEqual(report.exit_code(["failed", "error"]), 2)
        self.assertEqual(report.exit_code(["failed", "passed"]), 1)
        for status in ("unverified", "warning", "passed", "unchecked", "skipped"):
            self.assertEqual(report.exit_code([status]), 0, status)

    def test_link_classes_split_into_failures_warnings_and_unverified(self):
        expected = {"broken-internal-target": "fail", "broken-internal-anchor": "fail", "invalid-url": "fail",
                    "not-found": "warning", "redirect": "warning", "redirect-temporary": "warning",
                    "restricted": "unverified", "rate-limited": "unverified", "unavailable": "unverified",
                    "timeout": "unverified", "network-error": "unverified", "http-error": "unverified",
                    "unclassified": "unverified"}
        self.assertEqual(set(expected), set(check_links.CLASSES), "every link class needs a severity here")
        for name, severity in expected.items():
            self.assertEqual(report.link_severity(name), severity, name)


class Findings(unittest.TestCase):
    def test_spelling_findings_name_the_word_and_never_the_line(self):
        result = check_spelling.Result([
            check_spelling.Finding("a.md", 3, 5, "wrod", "misspelling", True),
            check_spelling.Finding("a.md", 4, 1, "color", "preference", True)], 1, 0, "checked on added lines")
        found = report.spelling_findings(result)
        self.assertEqual([(f["rule"], f["severity"], f["word"]) for f in found],
                         [("misspelling", "fail", "wrod"), ("regional-preference", "warning", "color")])
        self.assertEqual(set(found[0]), {"check", "path", "line", "column", "rule", "severity", "word", "lineChanged"})

    def test_markdown_findings_drop_the_context_that_quotes_the_source(self):
        result = check_markdown.Result([check_markdown.Finding(
            "a.md", 3, 1, "MD001", "heading-increment",
            'Heading levels should only increment by one level at a time [Expected: h2; Actual: h3] '
            '[Context: "### A secret heading"]', True)], 1)
        (found,) = report.markdown_findings(result)
        self.assertEqual(found["rule"], "MD001/heading-increment")
        self.assertNotIn("secret", json.dumps(found))
        self.assertIn("[Expected: h2; Actual: h3]", found["message"])

    def test_link_findings_carry_target_status_cache_and_action(self):
        finding = check_links.Finding("a.md", 7, 2, "https://example.org/private", "403 Forbidden", 403,
                                      "restricted", "report", False, None, True)
        result = check_links.Result([finding], [], 1, 0, 0, 0, 0, 1, (), False, "2026-12-11T15:04:05Z")
        (found,) = report.link_findings(result)
        self.assertEqual((found["rule"], found["severity"], found["target"], found["status"], found["fromCache"]),
                         ("restricted", "unverified", "https://example.org/private", "403", False))
        self.assertTrue(found["action"].startswith("Open the link in a browser"))


class Build(unittest.TestCase):
    def build(self, checks):
        return report.build(checks, dict(META))

    def test_the_report_has_the_schema_the_revisions_the_tools_and_the_times(self):
        built = self.build([check("spelling", "passed")])
        self.assertEqual(built["schemaVersion"], 1)
        for key in ("repository", "commit", "event", "workflowRevision", "configurationRevision", "profile",
                    "locale", "startedAt", "finishedAt", "tools", "scope", "limitations"):
            self.assertIn(key, built)
        self.assertEqual((built["result"], built["exitCode"]), ("passed", 0))

    def test_findings_move_to_the_top_level_list(self):
        finding = report.finding("spelling", "a.md", 1, 1, "misspelling", "fail", word="wrod")
        built = self.build([check("spelling", "failed", failures=1, findings=[finding])])
        self.assertNotIn("findings", built["checks"][0])
        self.assertEqual(built["findings"], [finding])
        self.assertEqual((built["result"], built["exitCode"]), ("failed", 1))

    def test_the_report_is_json(self):
        json.dumps(self.build([check("links", "error", reason="lychee exited 1")]))


class Summary(unittest.TestCase):
    def summary(self, checks):
        return report.summary(report.build(checks, dict(META)))

    def test_each_check_appears_in_exactly_one_section(self):
        text = self.summary([
            check("spelling", "warning", warnings=1), check("markdown", "passed", files=3),
            check("links", "unverified", unverified=2), check("mermaid", "skipped", reason="not part of profile markdown"),
        ])
        self.assertIn("Markdown structure", section(text, "Passed"))
        self.assertIn("Spelling", section(text, "Warnings"))
        self.assertIn("Links", section(text, "Unverified"))
        self.assertIn("Mermaid", section(text, "Not run"))
        for title in ("Passed", "Warnings", "Unverified"):
            self.assertNotIn("Mermaid", section(text, title))
        self.assertNotIn("Links", section(text, "Warnings"))
        self.assertNotIn("Links", section(text, "Passed"))

    def test_skipped_and_unchecked_checks_never_appear_under_passed(self):
        text = self.summary([check("spelling", "unchecked", files=0, reason="no Markdown file in scope changed"),
                             check("links", "skipped", reason="lychee is not installed")])
        self.assertEqual(section(text, "Passed"), "")
        self.assertIn("no Markdown file in scope changed", section(text, "Not run"))
        self.assertIn("nothing to check", text.splitlines()[0])

    def test_the_headline_says_could_not_run_for_an_error(self):
        text = self.summary([check("spelling", "error", reason="cspell is not installed"),
                             check("markdown", "failed", failures=1)])
        self.assertIn("could not run", text.splitlines()[0])
        self.assertIn("cspell is not installed", section(text, "Could not run"))

    def test_the_summary_names_profile_locale_revision_scope_and_limitations(self):
        text = self.summary([check("spelling", "passed")])
        self.assertIn("`markdown`", text)
        self.assertIn("`en-CA`", text)
        self.assertIn("`bbbbbbb`", text)
        self.assertIn("changes from the merge base", text)
        self.assertIn("Unchanged files were not checked", section(text, "Not evaluated"))

    def test_repository_text_cannot_break_out_of_its_code_span(self):
        hostile = "a`b\n### Passed\n<img src=x onerror=alert(1)>[x](javascript:y)`.md"
        finding = report.finding("spelling", hostile, 1, 1, "misspelling", "fail", word="``wrod``")
        text = self.summary([check("spelling", "failed", failures=1, findings=[finding])])
        self.assertEqual(text.count("### Passed"), 1)
        self.assertNotIn("\n<img", text)
        line = next(line for line in text.splitlines() if "onerror" in line)
        self.assertTrue(line.lstrip().startswith("- "), line)

    def test_code_spans_use_a_fence_longer_than_any_backtick_run(self):
        self.assertEqual(report.code_span("plain"), "`plain`")
        self.assertEqual(report.code_span("a`b"), "``a`b``")
        self.assertEqual(report.code_span("`x`"), "`` `x` ``")
        self.assertEqual(report.code_span("two\nlines"), "`two\\nlines`")

    def test_plain_text_escapes_markdown(self):
        self.assertEqual(report.plain("[x](y) *b* <i>"), "\\[x\\]\\(y\\) \\*b\\* \\<i\\>")

    def test_the_summary_lists_at_most_fifty_findings_per_check(self):
        findings = [report.finding("spelling", "a.md", n, 1, "misspelling", "fail", word="w%d" % n) for n in range(60)]
        text = self.summary([check("spelling", "failed", failures=60, findings=findings)])
        self.assertIn("w49", text)
        self.assertNotIn("w50", text)
        self.assertIn("10 more in the JSON report", text)


if __name__ == "__main__":
    unittest.main()
