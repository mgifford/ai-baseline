# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 2.4: regional preference warns on added prose lines and never changes the exit code.

Each test builds a small git repository with a base branch and a feature branch, then runs
the spelling check as `--changed-from main`, so "added" and "unchanged" are real git facts.
"""
import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from quality import check_spelling
from quality.tests.support import node_tool

BASE_DOC = "# Title\n\nThe color of the old line stays.\n"


class Repo:
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.path = os.path.realpath(self.tmp.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false"] + list(args), cwd=self.path, check=True, capture_output=True)

    def write(self, name, text):
        with open(os.path.join(self.path, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self, message="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run(self, *argv):
        """Run the spelling command in this repository. Returns (exit code, stdout, stderr)."""
        before = os.getcwd()
        out, err = io.StringIO(), io.StringIO()
        os.chdir(self.path)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check_spelling.main(list(argv))
        finally:
            os.chdir(before)
        return code, out.getvalue(), err.getvalue()


def lines_starting(output, word):
    return [line for line in output.splitlines() if line.startswith(word)]


class PreferenceOnAddedLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_tool("cspell")

    def feature(self, doc):
        repo = Repo(self)
        repo.write("doc.md", BASE_DOC)
        repo.write("other.md", "# Other\n\nThe color here too.\n")
        repo.commit("base")
        repo.git("switch", "-q", "-c", "feature")
        repo.write("doc.md", doc)
        repo.commit("feature")
        return repo

    def test_an_american_spelling_on_an_added_prose_line_gives_one_warning_and_exit_0(self):
        repo = self.feature(BASE_DOC + "\nA new prose line about color.\n")
        code, out, err = repo.run("--locale", "en-CA", "--changed-from", "main")
        self.assertEqual(0, code, out + err)
        self.assertEqual(['WARN  doc.md:5:24  regional preference: "color" is an American spelling; this repository uses en-CA'],
                         lines_starting(out, "WARN"))
        self.assertEqual([], lines_starting(out, "FAIL"))

    def test_the_same_word_in_code_quotations_identifiers_and_unchanged_lines_gives_nothing(self):
        added = (
            "\n`color` in inline code and getColor() in prose.\n"
            "\n> A quotation about the color.\n"
            "\n```css\n.box { color: red; }\n```\n"
            "\nSee https://example.org/color/ for more.\n"
        )
        repo = self.feature(BASE_DOC + added)
        code, out, err = repo.run("--locale", "en-CA", "--changed-from", "main")
        self.assertEqual(0, code, out + err)
        self.assertEqual([], lines_starting(out, "WARN"), out)
        # Line 3 holds "color" too. It is not an added line, so it gives nothing.

    def test_a_file_that_did_not_change_is_not_checked(self):
        repo = self.feature(BASE_DOC + "\nA clean new line.\n")
        code, out, err = repo.run("--locale", "en-CA", "--changed-from", "main")
        self.assertEqual(0, code, out + err)
        self.assertIn("1 file(s) checked", out)
        self.assertNotIn("other.md", out)

    def test_preference_added_without_a_base_is_skipped_and_says_so(self):
        repo = self.feature(BASE_DOC + "\nA clean line.\n")
        code, out, err = repo.run("--locale", "en-CA", "doc.md")
        self.assertEqual(0, code, out + err)
        self.assertEqual([], lines_starting(out, "WARN"))
        self.assertIn("preference: skipped: no base, so there are no added lines to judge", out)

    def test_preference_all_warns_on_every_line_and_still_exits_0(self):
        repo = self.feature(BASE_DOC + "\nA clean line.\n")
        code, out, err = repo.run("--locale", "en-CA", "--preference", "all", "doc.md")
        self.assertEqual(0, code, out + err)
        self.assertEqual(1, len(lines_starting(out, "WARN")), out)

    def test_locales_without_a_preference_layer_say_so(self):
        repo = self.feature(BASE_DOC + "\nA colour and a color.\n")
        for locale in ("en-US", "en-GB"):
            with self.subTest(locale=locale):
                code, out, err = repo.run("--locale", locale, "--changed-from", "main")
                self.assertEqual([], lines_starting(out, "WARN"))
                self.assertIn("preference: not applicable: %s has no preference layer" % locale, out)

    def test_the_locale_is_read_from_the_repository_cspell_json(self):
        repo = self.feature(BASE_DOC + "\nA new prose line about color.\n")
        repo.write("cspell.json", '{"version": "0.2", "language": "en-CA"}\n')
        code, out, err = repo.run("--changed-from", "main")
        self.assertEqual(0, code, out + err)
        self.assertEqual(1, len(lines_starting(out, "WARN")), out)


class ValidityOnChangedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_tool("cspell")

    def test_a_misspelling_on_an_added_line_fails_with_exit_1(self):
        repo = Repo(self)
        repo.write("doc.md", BASE_DOC)
        repo.commit("base")
        repo.git("switch", "-q", "-c", "feature")
        repo.write("doc.md", BASE_DOC + "\nWe recieve it.\n")
        repo.commit("feature")
        code, out, err = repo.run("--locale", "en-CA", "--changed-from", "main")
        self.assertEqual(1, code, out + err)
        self.assertEqual(['FAIL  doc.md:5:4  misspelling: "recieve" [line changed]'], lines_starting(out, "FAIL"))

    def test_a_misspelling_on_an_unchanged_line_of_a_changed_file_also_fails_and_says_so(self):
        repo = Repo(self)
        repo.write("doc.md", "# Title\n\nWe recieve it.\n")
        repo.commit("base")
        repo.git("switch", "-q", "-c", "feature")
        repo.write("doc.md", "# Title\n\nWe recieve it.\n\nA clean line.\n")
        repo.commit("feature")
        code, out, err = repo.run("--locale", "en-US", "--changed-from", "main")
        self.assertEqual(1, code, out + err)
        self.assertEqual(['FAIL  doc.md:3:4  misspelling: "recieve" [line not changed]'], lines_starting(out, "FAIL"))

    def test_uncommitted_and_untracked_files_count_as_changed(self):
        repo = Repo(self)
        repo.write("doc.md", BASE_DOC)
        repo.commit("base")
        repo.write("new.md", "# New\n\nA zzzzword here.\n")
        code, out, err = repo.run("--locale", "en-US", "--changed-from", "main")
        self.assertEqual(1, code, out + err)
        self.assertIn("new.md:3:3", out)

    def test_a_file_the_repository_excludes_is_counted_as_excluded_not_passed(self):
        repo = Repo(self)
        repo.write("doc.md", BASE_DOC)
        repo.write("cspell.json", '{"version": "0.2", "ignorePaths": ["generated.md"]}\n')
        repo.commit("base")
        repo.git("switch", "-q", "-c", "feature")
        repo.write("generated.md", "A zzzzword in a generated file.\n")
        repo.write("doc.md", BASE_DOC + "\nA clean line.\n")
        repo.commit("feature")
        code, out, err = repo.run("--locale", "en-US", "--changed-from", "main")
        self.assertEqual(0, code, out + err)
        self.assertIn("1 file(s) checked, 1 excluded by the repository's cspell configuration", out)


class ErrorsAreNotFindings(unittest.TestCase):
    """Anything that stops the check from knowing the answer ends with exit 2, never 0 or 1."""

    @classmethod
    def setUpClass(cls):
        node_tool("cspell")

    def repo(self):
        repo = Repo(self)
        repo.write("doc.md", BASE_DOC)
        repo.commit("base")
        return repo

    def test_a_missing_base_reference_exits_2(self):
        code, out, err = self.repo().run("--locale", "en-US", "--changed-from", "no-such-branch")
        self.assertEqual(2, code)
        self.assertIn("ERROR: base reference not found: 'no-such-branch'", err)
        self.assertEqual("", out)

    def test_a_reference_that_looks_like_an_option_exits_2(self):
        code, out, err = self.repo().run("--locale", "en-US", "--changed-from=--upload-pack=x")
        self.assertEqual(2, code)
        self.assertIn("not a usable reference", err)

    def test_an_unsupported_locale_exits_2(self):
        code, out, err = self.repo().run("--locale", "fr-CA", "doc.md")
        self.assertEqual(2, code)
        self.assertIn("unsupported locale", err)

    def test_a_broken_repository_configuration_exits_2_not_1(self):
        repo = self.repo()
        repo.write("cspell.json", '{"version": "0.2", "import": ["./does-not-exist.json"]}\n')
        code, out, err = repo.run("--locale", "en-US", "doc.md")
        self.assertEqual(2, code, out)
        self.assertIn("ERROR: cspell reported", err)

    def test_naming_no_files_and_no_base_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as caught:
            with contextlib.redirect_stderr(io.StringIO()):
                self.repo().run("--locale", "en-US")
        self.assertEqual(2, caught.exception.code)


if __name__ == "__main__":
    unittest.main()
