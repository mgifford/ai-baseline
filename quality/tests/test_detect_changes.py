# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 3.1: reading what changed between two commits.

Every test builds a small git repository. The rules under test are in
quality/docs/phase-3-design.md, section 5: references are verified, the diff starts at the merge
base, names are read NUL-delimited, and a failure is an error, never an empty change set.
"""
import os
import subprocess
import unittest

from quality import detect_changes as dc
from quality.tests.support import GitRepo


def statuses(changes):
    return sorted((c.status, c.path, c.old_path) for c in changes)


class ReadsChanges(unittest.TestCase):
    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("keep.md")
        self.repo.write("edit.md", "# Edit\n\nOne.\nTwo.\n")
        self.repo.write("gone.md")
        self.repo.write("old name.md", "# Moved\n\n" + "A line that stays the same.\n" * 10)
        self.base = self.repo.commit("base")

    def changes(self):
        head = self.repo.commit("head")
        return dc.read_changes(self.base, head, self.repo.path)

    def test_added_modified_and_deleted_files(self):
        self.repo.write("new.md", "# New\n\nNothing like the deleted file.\n")  # same text would be a rename
        self.repo.write("edit.md", "# Edit\n\nOne.\nTwo changed.\n")
        self.repo.remove("gone.md")
        self.assertEqual(statuses(self.changes()), [
            ("added", "new.md", None), ("deleted", "gone.md", None), ("modified", "edit.md", None)])

    def test_a_rename_keeps_both_paths_and_the_similarity(self):
        os.rename(os.path.join(self.repo.path, "old name.md"), os.path.join(self.repo.path, "new name.md"))
        (change,) = self.changes()
        self.assertEqual((change.status, change.path, change.old_path), ("renamed", "new name.md", "old name.md"))
        self.assertEqual(change.similarity, 100)

    def test_names_with_spaces_newlines_quotes_and_accents_pass_through_unchanged(self):
        names = ["with space.md", "line\nbreak.md", 'quote"d.md', "café.md", "tab\there.md"]
        for name in names:
            self.repo.write(name)
        self.assertEqual(sorted(c.path for c in self.changes()), sorted(names))

    def test_a_type_change_is_reported_as_one(self):
        self.repo.remove("keep.md")
        os.symlink("edit.md", os.path.join(self.repo.path, "keep.md"))
        (change,) = self.changes()
        self.assertEqual((change.status, change.path), ("type-changed", "keep.md"))

    def test_an_empty_change_set_is_empty_and_not_an_error(self):
        self.assertEqual(self.changes(), [])

    def test_the_diff_starts_at_the_merge_base_not_at_the_tip_of_the_base(self):
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.write("feature.md")
        head = self.repo.commit("feature")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("later-on-main.md")
        main_tip = self.repo.commit("main moves on")
        mb = dc.merge_base(main_tip, head, self.repo.path)
        self.assertEqual(mb, self.base)
        self.assertEqual([c.path for c in dc.read_changes(mb, head, self.repo.path)], ["feature.md"])

    def test_added_lines_of_a_modified_file(self):
        self.repo.write("edit.md", "# Edit\n\nOne.\nTwo changed.\nThree.\n")
        head = self.repo.commit("head")
        (change,) = dc.read_changes(self.base, head, self.repo.path)
        self.assertEqual(dc.added_lines(self.base, head, change, self.repo.path), {4, 5})

    def test_added_lines_of_a_renamed_file_are_only_the_new_ones(self):
        os.rename(os.path.join(self.repo.path, "old name.md"), os.path.join(self.repo.path, "renamed.md"))
        with open(os.path.join(self.repo.path, "renamed.md"), "a", encoding="utf-8") as handle:
            handle.write("A new last line.\n")
        head = self.repo.commit("head")
        (change,) = dc.read_changes(self.base, head, self.repo.path)
        self.assertEqual(change.status, "renamed")
        self.assertEqual(dc.added_lines(self.base, head, change, self.repo.path), {13})

    def test_every_line_of_an_added_file_is_added(self):
        self.repo.write("new.md", "# New\n\nA.\nB.\n")
        head = self.repo.commit("head")
        (change,) = dc.read_changes(self.base, head, self.repo.path)
        self.assertEqual(dc.added_lines(self.base, head, change, self.repo.path), {1, 2, 3, 4})


class ParsesNameStatus(unittest.TestCase):
    """Statuses that are hard to produce in a test repository, from raw `git diff -z` bytes."""

    def test_copies_and_scores(self):
        raw = b"C075\0a.md\0b.md\0R100\0c.md\0d.md\0M\0e.md\0"
        changes = dc.parse_name_status(raw)
        self.assertEqual([(c.status, c.old_path, c.path, c.similarity) for c in changes], [
            ("copied", "a.md", "b.md", 75), ("renamed", "c.md", "d.md", 100), ("modified", None, "e.md", None)])

    def test_unrecognised_statuses_are_kept_as_unknown_with_their_letter(self):
        changes = dc.parse_name_status(b"U\0conflict.md\0X\0odd.md\0")
        self.assertEqual([(c.status, c.code, c.path) for c in changes],
                         [("unknown", "U", "conflict.md"), ("unknown", "X", "odd.md")])

    def test_a_truncated_record_is_an_error_not_a_shorter_list(self):
        with self.assertRaises(dc.DetectionError):
            dc.parse_name_status(b"R100\0only-one-name.md\0")


class References(unittest.TestCase):
    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("a.md")
        self.base = self.repo.commit("base")

    def test_a_missing_reference_is_an_error(self):
        with self.assertRaises(dc.DetectionError) as caught:
            dc.resolve("no-such-branch", self.repo.path)
        self.assertIn("no-such-branch", str(caught.exception))

    def test_a_reference_to_something_that_is_not_a_commit_is_an_error(self):
        blob = self.repo.git("rev-parse", "HEAD:a.md").strip()
        with self.assertRaises(dc.DetectionError):
            dc.resolve(blob, self.repo.path)

    def test_a_reference_that_looks_like_an_option_is_refused_before_git_sees_it(self):
        for ref in ("-h", "--output=x", ""):
            with self.assertRaises(dc.DetectionError):
                dc.resolve(ref, self.repo.path)

    def test_a_valid_reference_resolves_to_a_full_sha(self):
        self.assertEqual(dc.resolve("main", self.repo.path), self.base)

    def test_unrelated_histories_have_no_merge_base(self):
        self.repo.git("checkout", "-q", "--orphan", "other")
        self.repo.write("b.md")
        other = self.repo.commit("unrelated")
        with self.assertRaises(dc.DetectionError) as caught:
            dc.merge_base(self.base, other, self.repo.path)
        self.assertIn("no common history", str(caught.exception))

    def test_a_shallow_clone_without_the_merge_base_says_to_fetch_more(self):
        self.repo.git("checkout", "-q", "-b", "feature")
        for n in range(3):
            self.repo.write("f%d.md" % n)
            self.repo.commit("feature %d" % n)
        self.repo.git("checkout", "-q", "main")
        for n in range(3):
            self.repo.write("m%d.md" % n)
            self.repo.commit("main %d" % n)
        clone = GitRepo(self)
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-single-branch",
                        "file://" + self.repo.path, clone.path + "/c"], check=True, capture_output=True)
        path = clone.path + "/c"
        main = dc.resolve("origin/main", path)
        feature = dc.resolve("origin/feature", path)
        with self.assertRaises(dc.DetectionError) as caught:
            dc.merge_base(main, feature, path)
        self.assertIn("shallow", str(caught.exception))
        self.assertIn("fetch-depth", str(caught.exception))


class MarkdownFiles(unittest.TestCase):
    def test_lists_tracked_markdown_at_the_commit_not_the_working_tree(self):
        repo = GitRepo(self)
        repo.write("a.md")
        repo.write("docs/b.md")
        repo.write("notes.txt", "text")
        head = repo.commit("files")
        repo.write("untracked.md")
        self.assertEqual(dc.markdown_files(head, repo.path), ["a.md", "docs/b.md"])

    def test_the_paths_filter_applies(self):
        repo = GitRepo(self)
        for name in ("a.md", "docs/b.md", "reflections/c.md", "reflections/deep/d.md"):
            repo.write(name)
        head = repo.commit("files")
        self.assertEqual(dc.markdown_files(head, repo.path, dc.PathFilter("!reflections/**")),
                         ["a.md", "docs/b.md"])


class Paths(unittest.TestCase):
    def matches(self, text, path):
        return path in dc.PathFilter(text)

    def test_no_patterns_means_every_path(self):
        self.assertTrue(self.matches("", "deep/down/a.md"))

    def test_a_star_stays_inside_one_directory(self):
        self.assertTrue(self.matches("*.md", "a.md"))
        self.assertFalse(self.matches("*.md", "docs/a.md"))

    def test_a_double_star_crosses_directories(self):
        self.assertTrue(self.matches("**/*.md", "a.md"))
        self.assertTrue(self.matches("**/*.md", "docs/deep/a.md"))
        self.assertTrue(self.matches("docs/**", "docs/deep/a.md"))
        self.assertFalse(self.matches("docs/**", "other/a.md"))

    def test_a_question_mark_is_one_character_but_not_a_slash(self):
        self.assertTrue(self.matches("a?.md", "ab.md"))
        self.assertFalse(self.matches("a?.md", "a/.md"))

    def test_an_exclusion_wins_whatever_the_order(self):
        for text in ("docs/**\n!docs/drafts/**", "!docs/drafts/**\ndocs/**"):
            self.assertTrue(self.matches(text, "docs/a.md"))
            self.assertFalse(self.matches(text, "docs/drafts/a.md"))

    def test_only_exclusions_include_everything_else(self):
        self.assertTrue(self.matches("!archive/**", "README.md"))
        self.assertFalse(self.matches("!archive/**", "archive/old.md"))

    def test_blank_lines_and_surrounding_spaces_are_ignored(self):
        self.assertTrue(self.matches("\n  docs/**  \n\n", "docs/a.md"))

    def test_special_characters_are_literal(self):
        self.assertTrue(self.matches("a+b (1).md", "a+b (1).md"))
        self.assertFalse(self.matches("a.md", "axmd"))

    def test_unsupported_or_unsafe_patterns_are_refused(self):
        for bad in ("[ab].md", "{a,b}.md", "../outside.md", "docs/../x.md", "/abs.md", "back\\slash.md", "!"):
            with self.assertRaises(ValueError, msg=bad):
                dc.PathFilter(bad)

    def test_too_many_or_too_long_patterns_are_refused(self):
        with self.assertRaises(ValueError):
            dc.PathFilter("\n".join("p%d/**" % n for n in range(101)))
        with self.assertRaises(ValueError):
            dc.PathFilter("a" * 201)



class Plans(unittest.TestCase):
    """build_plan: the JSON plan that the run reads. Fallback and "never empty on failure" live here."""

    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("README.md")
        self.repo.write("docs/a.md", "# A\n\nOne.\n")
        self.repo.write("reflections/r.md")
        self.base = self.repo.commit("base")

    def plan(self, **options):
        options.setdefault("base", self.base)
        return dc.build_plan(self.repo.path, **options)

    def check(self, plan, name):
        return next(c for c in plan["checks"] if c["id"] == name)

    def test_a_changed_scope_plan_names_files_reasons_and_added_lines(self):
        self.repo.write("docs/a.md", "# A\n\nOne.\nTwo.\n")
        self.repo.commit("edit")
        plan = self.plan()
        self.assertEqual(plan["schemaVersion"], 1)
        self.assertEqual((plan["scope"], plan["fallback"]), ("changed", False))
        self.assertEqual(plan["mergeBase"], self.base)
        self.assertEqual(self.check(plan, "spelling")["files"], ["docs/a.md"])
        self.assertEqual(plan["addedLines"], {"docs/a.md": [[4, 4]]})
        self.assertEqual(plan["changes"], [{"status": "modified", "path": "docs/a.md"}])
        self.assertEqual(plan["markdownInScope"], 3)

    def test_an_empty_change_set_is_a_plan_with_nothing_to_check_not_an_error(self):
        plan = self.plan()
        self.assertEqual(plan["scope"], "changed")
        self.assertEqual(plan["changes"], [])
        for check in plan["checks"]:
            self.assertEqual(check["files"], [])
            self.assertEqual(check["reasons"], ["no Markdown file in scope changed"])

    def test_without_a_base_every_markdown_file_in_paths_is_checked(self):
        plan = self.plan(base=None, paths="!reflections/**", full_reason="manual run")
        self.assertEqual(plan["scope"], "full")
        self.assertEqual(plan["scopeReason"], "manual run")
        self.assertEqual(self.check(plan, "markdown")["files"], ["README.md", "docs/a.md"])
        self.assertEqual(self.check(plan, "links")["localOnlyFiles"], [])
        self.assertEqual(plan["paths"], ["!reflections/**"])

    def test_a_missing_base_is_an_error_without_the_fallback(self):
        with self.assertRaises(dc.DetectionError):
            self.plan(base="no-such-branch")

    def test_the_fallback_turns_a_detection_error_into_a_full_plan_that_says_why(self):
        plan = self.plan(base="no-such-branch", fallback=True)
        self.assertEqual((plan["scope"], plan["fallback"]), ("full", True))
        self.assertIn("no-such-branch", plan["scopeReason"])
        self.assertEqual(self.check(plan, "spelling")["files"], ["README.md", "docs/a.md", "reflections/r.md"])

    def test_the_fallback_also_covers_unrelated_histories(self):
        self.repo.git("checkout", "-q", "--orphan", "other")
        self.repo.write("other.md")
        self.repo.commit("unrelated")
        plan = self.plan(fallback=True)
        self.assertEqual(plan["scope"], "full")
        self.assertIn("no common history", plan["scopeReason"])

    def test_a_full_plan_that_would_check_nothing_is_an_error_even_with_the_fallback(self):
        for options in ({"base": None}, {"base": "no-such-branch", "fallback": True}):
            with self.assertRaises(dc.DetectionError) as caught:
                self.plan(paths="nothing/**", **options)
            self.assertIn("nothing/**", str(caught.exception))

    def test_an_invalid_head_is_an_error_even_with_the_fallback(self):
        with self.assertRaises(dc.DetectionError):
            self.plan(head="no-such-head", fallback=True)

    def test_checks_that_are_not_selected_or_not_in_the_profile_are_listed_as_skipped(self):
        plan = self.plan(checks="spelling")
        self.assertEqual([c["id"] for c in plan["checks"]], ["spelling"])
        self.assertEqual([s["id"] for s in plan["skipped"]], ["markdown", "links", "mermaid", "accessibility"])

    def test_files_that_no_check_reads_are_counted(self):
        self.repo.write("src/app.py", "print(1)\n")
        self.repo.commit("code")
        plan = self.plan()
        self.assertEqual(plan["notEvaluated"], {"count": 1, "paths": ["src/app.py"]})

    def test_a_word_list_named_by_the_repository_s_cspell_file_widens_spelling(self):
        self.repo.write("cspell.json", '{"import": ["./config/team.json"]}')
        self.repo.write("config/team.json", '// comments allowed\n{"dictionaryDefinitions": [{"name": "team", "path": "./team.txt"}]}')
        self.repo.write("config/team.txt", "alpha\n")
        base = self.repo.commit("configuration")
        self.repo.write("config/team.txt", "alpha\nbeta\n")
        self.repo.commit("new word")
        plan = self.plan(base=base)
        self.assertEqual(self.check(plan, "spelling")["files"], ["README.md", "docs/a.md", "reflections/r.md"])
        self.assertEqual(self.check(plan, "markdown")["files"], [])

    def test_a_file_the_markdownlint_configuration_extends_widens_structure(self):
        self.repo.write(".markdownlint-cli2.jsonc", '{"config": {"extends": "lint/base.jsonc"}}')
        self.repo.write("lint/base.jsonc", '{"MD013": false}')
        base = self.repo.commit("configuration")
        self.repo.write("lint/base.jsonc", '{"MD013": true}')
        self.repo.commit("rule change")
        plan = self.plan(base=base)
        self.assertEqual(len(self.check(plan, "markdown")["files"]), 3)


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("a.md")
        self.base = self.repo.commit("base")

    def run_main(self, *argv):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dc.main(list(argv), cwd=self.repo.path)
        return code, out.getvalue(), err.getvalue()

    def test_it_prints_the_plan_as_json(self):
        import json
        code, out, _ = self.run_main("--base", "main")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["scope"], "changed")

    def test_a_missing_base_exits_2_with_the_reason(self):
        code, _, err = self.run_main("--base", "no-such-branch")
        self.assertEqual(code, 2)
        self.assertIn("no-such-branch", err)

    def test_the_fallback_option_exits_0_with_a_full_plan(self):
        import json
        code, out, _ = self.run_main("--base", "no-such-branch", "--fallback", "full")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["scope"], "full")

    def test_a_bad_paths_value_exits_2(self):
        code, _, err = self.run_main("--paths", "../x")
        self.assertEqual(code, 2)
        self.assertIn("..", err)


if __name__ == "__main__":
    unittest.main()
