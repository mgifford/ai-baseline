# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 3.2: Profile A impact rules, one case per row of quality/docs/phase-3-design.md, section 6.

The rules are a pure function of the change list, so these tests need no git repository.
"""
import unittest

from quality import impact
from quality.detect_changes import Change

ALL = ("spelling", "markdown", "links")
MARKDOWN = ["README.md", "docs/a.md", "docs/b.md"]


def change(status, path, old=None, code=None):
    letter = code or {"added": "A", "modified": "M", "deleted": "D", "renamed": "R", "copied": "C",
                      "type-changed": "T"}.get(status, "X")
    return Change(status, path, old, 100 if old else None, letter)


def classify(changes, selected=ALL, markdown=MARKDOWN, dependencies=None, self_check=False):
    return impact.classify(changes, markdown, selected, dependencies or {}, self_check)


class Rows(unittest.TestCase):
    def assertScope(self, checks, check, files=(), local_only=()):
        self.assertEqual(checks[check]["files"], sorted(files), check)
        if check == "links":
            self.assertEqual(checks[check]["localOnlyFiles"], sorted(local_only), check)

    def test_a_changed_markdown_file_gets_every_check_on_that_file_only(self):
        for status in ("added", "modified", "copied", "type-changed"):
            checks, skipped = classify([change(status, "docs/a.md", "README.md" if status == "copied" else None)])
            for check in ALL:
                self.assertScope(checks, check, ["docs/a.md"])
                self.assertIn("changed Markdown", checks[check]["reasons"])
            self.assertEqual(skipped, [])

    def test_a_deleted_file_sends_the_links_check_over_every_file_for_local_targets_only(self):
        checks, skipped = classify([change("deleted", "img/chart.png")])
        self.assertScope(checks, "spelling")
        self.assertScope(checks, "markdown")
        self.assertScope(checks, "links", [], MARKDOWN)
        self.assertIn("img/chart.png was removed: inbound references", checks["links"]["reasons"])
        self.assertEqual(skipped, [])

    def test_a_rename_checks_the_new_file_and_looks_for_references_to_the_old_one(self):
        checks, _ = classify([change("renamed", "docs/b.md", old="docs/old.md")])
        self.assertScope(checks, "spelling", ["docs/b.md"])
        self.assertScope(checks, "links", ["docs/b.md"], ["README.md", "docs/a.md"])
        self.assertIn("docs/old.md was removed: inbound references", checks["links"]["reasons"])

    def test_spelling_configuration_widens_spelling_only(self):
        for name in ("cspell.json", ".cspell.json", "cspell.yaml", "cspell.yml", "cspell.config.js", ".cspell.config.yaml"):
            checks, skipped = classify([change("modified", name)])
            self.assertScope(checks, "spelling", MARKDOWN)
            self.assertScope(checks, "markdown")
            self.assertScope(checks, "links")
            self.assertEqual(skipped, [], name)

    def test_a_file_the_spelling_configuration_reads_widens_spelling(self):
        checks, skipped = classify([change("modified", "words/team.txt")], dependencies={"spelling": {"words/team.txt"}})
        self.assertScope(checks, "spelling", MARKDOWN)
        self.assertEqual(skipped, [])

    def test_markdownlint_configuration_widens_structure_only(self):
        for name in (".markdownlint-cli2.jsonc", ".markdownlint.yaml", ".markdownlint.json"):
            checks, _ = classify([change("modified", name)])
            self.assertScope(checks, "markdown", MARKDOWN)
            self.assertScope(checks, "spelling")

    def test_a_file_the_markdownlint_configuration_extends_widens_structure(self):
        checks, _ = classify([change("modified", "lint/base.jsonc")], dependencies={"markdown": {"lint/base.jsonc"}})
        self.assertScope(checks, "markdown", MARKDOWN)

    def test_link_configuration_checks_every_file_for_local_targets_and_changed_files_for_everything(self):
        for name in ("lychee.toml", ".lycheeignore"):
            checks, _ = classify([change("modified", name), change("modified", "docs/a.md")])
            self.assertScope(checks, "links", ["docs/a.md"], ["README.md", "docs/b.md"])

    def test_dependencies_and_workflows_widen_every_check(self):
        for name in ("package.json", "package-lock.json", ".github/workflows/ci.yml", ".github/workflows/docs.yaml"):
            checks, skipped = classify([change("modified", name)])
            self.assertScope(checks, "spelling", MARKDOWN)
            self.assertScope(checks, "markdown", MARKDOWN)
            self.assertScope(checks, "links", [], MARKDOWN)
            self.assertEqual(skipped, [], name)

    def test_an_unknown_git_status_widens_every_check_and_names_the_status(self):
        checks, _ = classify([change("unknown", "odd.md", code="X")])
        self.assertScope(checks, "spelling", MARKDOWN)
        self.assertTrue(any("status X" in r for r in checks["spelling"]["reasons"]))

    def test_any_other_file_is_listed_as_not_evaluated(self):
        checks, skipped = classify([change("modified", "src/app.py"), change("added", "docs/cspell.json")])
        for check in ALL:
            self.assertScope(checks, check)
        self.assertEqual(skipped, ["docs/cspell.json", "src/app.py"])

    def test_markdown_outside_the_paths_filter_is_not_evaluated(self):
        checks, skipped = classify([change("modified", "reflections/x.md")])
        self.assertScope(checks, "spelling")
        self.assertEqual(skipped, ["reflections/x.md"])

    def test_the_quality_tree_counts_as_configuration_only_when_the_repository_checks_itself(self):
        checks, skipped = classify([change("modified", "quality/config/cspell/base.json")])
        self.assertEqual(skipped, ["quality/config/cspell/base.json"])
        for path in ("quality/config/cspell/base.json", "quality/dictionaries/ai-ml.txt", "quality/check_links.py"):
            checks, skipped = classify([change("modified", path)], self_check=True)
            self.assertScope(checks, "markdown", MARKDOWN)
            self.assertIn("%s changed, and is part of the checks themselves" % path, checks["markdown"]["reasons"])
            self.assertEqual(skipped, [])

    def test_tests_and_fixtures_are_not_configuration_even_when_the_repository_checks_itself(self):
        paths = ["quality/tests/test_run.py", "quality/fixtures/markdown/x.json", "quality/docs/notes.txt"]
        checks, skipped = classify([change("modified", p) for p in paths], self_check=True)
        self.assertScope(checks, "spelling")
        self.assertEqual(skipped, sorted(paths))

    def test_only_selected_checks_appear_and_a_deletion_without_links_is_not_evaluated(self):
        checks, skipped = classify([change("deleted", "img/chart.png")], selected=("spelling",))
        self.assertEqual(list(checks), ["spelling"])
        self.assertEqual(skipped, ["img/chart.png"])

    def test_nothing_changed_says_so_instead_of_leaving_the_reasons_empty(self):
        checks, skipped = classify([])
        for check in ALL:
            self.assertScope(checks, check)
            self.assertEqual(checks[check]["reasons"], ["no Markdown file in scope changed"])
        self.assertEqual(skipped, [])


class Profiles(unittest.TestCase):
    def test_selected_checks_follow_the_profile_order(self):
        self.assertEqual(impact.selected_checks("markdown", ""), ALL)
        self.assertEqual(impact.selected_checks("markdown", "links, spelling"), ("spelling", "links"))

    def test_unknown_profiles_and_checks_are_refused(self):
        with self.assertRaises(ValueError):
            impact.selected_checks("site", "")
        with self.assertRaises(ValueError):
            impact.selected_checks("markdown", "spelling,vale")
        with self.assertRaises(ValueError):
            impact.selected_checks("markdown", " , ")

    def test_checks_outside_the_profile_are_listed_as_skipped(self):
        self.assertEqual(impact.not_run("markdown", ("spelling",)), [
            {"id": "markdown", "reason": "not selected by the checks input"},
            {"id": "links", "reason": "not selected by the checks input"},
            {"id": "mermaid", "reason": "not part of profile markdown"},
            {"id": "accessibility", "reason": "not part of profile markdown"},
        ])


if __name__ == "__main__":
    unittest.main()
