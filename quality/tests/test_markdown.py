# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 2.5: the markdownlint baseline, tested with one valid and one invalid fixture per construct.

Fixtures cover brief 8: headings, nested lists, tables, images, code fences, Mermaid diagrams,
front matter, reference-style links and embedded HTML. Each invalid fixture must give exactly
the rule IDs named here, and each valid fixture none.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

from quality import check_markdown
from quality.tests.support import FIXTURES, node_tool

FIXTURE_DIR = FIXTURES / "markdown"

EXPECTED = {
    "headings-valid.md": set(),
    "headings-skipped-level.md": {"MD001"},
    "headings-duplicate-siblings.md": {"MD024"},
    "headings-no-title.md": {"MD041"},
    "lists-valid.md": set(),
    "lists-indent-invalid.md": {"MD007"},
    "lists-marker-invalid.md": {"MD004"},
    "tables-valid.md": set(),
    "tables-invalid.md": {"MD056"},
    # MD060 checks only how the pipes are spaced in the source; the shown table is the same. Off in the baseline.
    "tables-pipe-spacing.md": set(),
    "images-valid.md": set(),
    "images-invalid.md": {"MD045"},
    "fences-valid.md": set(),
    "fences-invalid.md": {"MD031", "MD040"},
    "mermaid-valid.md": set(),
    # LIMIT: markdownlint does not parse Mermaid, so a broken diagram passes. Phase 4 checks it.
    "mermaid-syntax-error.md": set(),
    "front-matter-title.md": set(),
    "front-matter-heading.md": set(),
    "front-matter-no-title.md": {"MD041"},
    "reference-links-valid.md": set(),
    "reference-links-invalid.md": {"MD052", "MD053"},
    "html-valid.md": set(),
    "html-invalid.md": {"MD033", "MD045"},
    # MD013 is off, so long lines pass.
    "long-line-valid.md": set(),
}


class Workspace(unittest.TestCase):
    """A temporary git repository holding a copy of the fixtures, so nothing real is touched."""

    @classmethod
    def setUpClass(cls):
        node_tool("markdownlint-cli2")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = os.path.realpath(cls.tmp.name)
        for name in os.listdir(str(FIXTURE_DIR)):
            shutil.copy(str(FIXTURE_DIR / name), cls.path)
        cls.git("init", "-q", "-b", "main")
        cls.git("add", "-A")
        cls.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                "commit", "-q", "-m", "fixtures")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args):
        return subprocess.run(["git"] + list(args), cwd=cls.path, check=True, capture_output=True, text=True).stdout


class Baseline(Workspace):
    def test_every_fixture_has_an_expectation_and_the_other_way_round(self):
        self.assertEqual(sorted(EXPECTED), sorted(os.listdir(str(FIXTURE_DIR))))

    def test_each_fixture_gives_exactly_the_expected_rule_ids(self):
        result = check_markdown.check(sorted(EXPECTED), self.path)
        self.assertEqual(len(EXPECTED), result.linted)
        found = {}
        for finding in result.findings:
            found.setdefault(finding.path, set()).add(finding.rule)
        for name, rules in sorted(EXPECTED.items()):
            with self.subTest(fixture=name):
                self.assertEqual(rules, found.get(name, set()))

    def test_findings_name_the_line(self):
        result = check_markdown.check(["headings-skipped-level.md", "tables-invalid.md"], self.path)
        self.assertEqual({("headings-skipped-level.md", 3, "MD001"), ("tables-invalid.md", 5, "MD056")},
                         {(f.path, f.row, f.rule) for f in result.findings})

    def test_a_run_changes_nothing(self):
        before = self.git("status", "--porcelain")
        check_markdown.check(sorted(EXPECTED), self.path)
        self.assertEqual("", before)
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_the_command_never_asks_markdownlint_to_write(self):
        command = check_markdown.build_command("markdownlint-cli2", ["a.md"], check_markdown.BASELINE)
        for flag in ("--fix", "--format"):
            self.assertNotIn(flag, command)
        self.assertEqual(":a.md", command[-1])

    def test_a_file_name_with_glob_characters_is_taken_literally(self):
        name = "odd [name] #1.md"
        with open(os.path.join(self.path, name), "w") as handle:
            handle.write("# Title\n\nText.\n")
        try:
            result = check_markdown.check([name], self.path)
        finally:
            os.remove(os.path.join(self.path, name))
        self.assertEqual((1, []), (result.linted, result.findings))

    def test_a_missing_file_is_an_error_not_a_pass(self):
        with self.assertRaises(check_markdown.ToolError):
            check_markdown.check(["does-not-exist.md"], self.path)

    def test_a_repository_configuration_replaces_the_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(str(FIXTURE_DIR / "headings-no-title.md"), folder)
            self.assertEqual({"MD041"}, {f.rule for f in check_markdown.check(["headings-no-title.md"], folder).findings})
            with open(os.path.join(folder, ".markdownlint-cli2.jsonc"), "w") as handle:
                handle.write('{ "config": { "extends": "%s", "MD041": false } }\n' % check_markdown.BASELINE)
            self.assertEqual([], check_markdown.check(["headings-no-title.md"], folder).findings)

    def test_fact_ignores_hides_a_named_file_and_the_count_does_not_show_it(self):
        # FACT (markdownlint-cli2 0.24.2): "ignores" skips a file that is named as a literal path,
        # yet "Linting: N files" still counts it. So an exclusion cannot be reported from the output.
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(str(FIXTURE_DIR / "headings-no-title.md"), folder)
            shutil.copy(str(FIXTURE_DIR / "headings-valid.md"), folder)
            with open(os.path.join(folder, ".markdownlint-cli2.jsonc"), "w") as handle:
                handle.write('{ "config": { "extends": "%s" }, "ignores": ["headings-no-title.md"] }\n' % check_markdown.BASELINE)
            result = check_markdown.check(["headings-no-title.md", "headings-valid.md"], folder)
        self.assertEqual((2, []), (result.linted, result.findings))

    def test_no_files_means_nothing_was_linted(self):
        self.assertEqual(([], 0), tuple(check_markdown.check([], self.path)))


if __name__ == "__main__":
    unittest.main()
