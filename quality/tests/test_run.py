# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 2.8: the profile runner, `python3 quality/run.py --profile markdown`.

The runner combines spelling, Markdown structure and links under one exit code:
0 nothing failed, 1 a check found a failure, 2 a check could not run (a required tool is
missing, a tool broke, the base reference is wrong). A check that did not run is never reported
as passed: it is "skipped", "unchecked" or "error", and the summary says which.
Each test that needs a real change set builds a small git repository.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from quality import detect_changes, run, tools
from quality.tests.support import ROOT, node_tool

CLEAN = "# New\n\nA plain sentence.\n"


class Repo:
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.path = os.path.realpath(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write("base.md", "# Base\n\nAn old line.\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("checkout", "-q", "-b", "feature")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                               "-c", "commit.gpgsign=false"] + list(args), cwd=self.path, check=True,
                              capture_output=True, text=True).stdout

    def write(self, name, text):
        with open(os.path.join(self.path, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def run(self, *argv):
        """Run the profile command here. Returns (exit code, stdout)."""
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = run.main(list(argv), cwd=self.path)
        except SystemExit as stop:
            code = stop.code
        return code, out.getvalue()


def ignore_the_environment_requirement(test):
    """These tests assume QUALITY_REQUIRE_TOOLS is unset, so they pass when continuous integration sets it."""
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    test.addCleanup(patcher.stop)
    os.environ.pop("QUALITY_REQUIRE_TOOLS", None)


def without_lychee():
    """Pretend lychee is not on PATH, whatever this machine has."""
    return mock.patch("quality.tools.path_tool", return_value=None)


def without_node_tool(missing):
    real = tools.node_tool
    return mock.patch("quality.tools.node_tool", side_effect=lambda name: None if name == missing else real(name))


class ProfileRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_tool("cspell")
        node_tool("markdownlint-cli2")

    def setUp(self):
        ignore_the_environment_requirement(self)
        self.repo = Repo(self)

    def profile(self, *extra):
        return self.repo.run("--profile", "markdown", "--changed-from", "main", *extra)

    def test_a_clean_change_passes_and_the_missing_optional_tool_is_skipped_not_passed(self):
        self.repo.write("new.md", CLEAN)
        with without_lychee():
            code, out = self.profile()
        self.assertEqual(code, 0, out)
        self.assertIn("spelling: passed", out)
        self.assertIn("Markdown structure: passed", out)
        self.assertIn("links: skipped (lychee is not installed", out)
        self.assertNotIn("links: passed", out)

    def test_a_misspelling_fails_the_run_and_the_other_checks_still_report(self):
        self.repo.write("new.md", "# New\n\nA mispeled wrod here.\n")
        with without_lychee():
            code, out = self.profile()
        self.assertEqual(code, 1, out)
        self.assertIn("spelling: failed", out)
        self.assertIn("Markdown structure: passed", out)
        self.assertIn('misspelling: "mispeled"', out)

    def test_the_markdown_summary_does_not_claim_files_were_checked_that_may_have_been_ignored(self):
        self.repo.write("new.md", CLEAN)
        with without_lychee():
            code, out = self.profile()
        self.assertIn("files that its own configuration ignores are counted but not checked", out)
        self.assertNotIn("linted", out)

    def test_exclusions_by_the_repository_s_configuration_appear_in_the_summary(self):
        self.repo.write("cspell.json", '{"ignorePaths": ["skip.md"]}')
        self.repo.write("skip.md", "# Skip\n\nA mispeled wrod here.\n")
        self.repo.write("new.md", CLEAN)
        with without_lychee():
            code, out = self.profile()
        self.assertEqual(code, 0, out)
        self.assertIn("spelling: passed (0 failure(s), 0 warning(s); 1 of 2 file(s) excluded by the repository's "
                      "cspell configuration)", out)

    def test_a_structure_finding_fails_the_run(self):
        self.repo.write("new.md", "# New\n\n### Jumps a level\n\nText.\n")
        with without_lychee():
            code, out = self.profile()
        self.assertEqual(code, 1, out)
        self.assertIn("Markdown structure: failed", out)
        self.assertIn("MD001/heading-increment", out)

    def test_a_missing_required_tool_exits_2_names_the_install_command_and_the_rest_still_runs(self):
        self.repo.write("new.md", "# New\n\n### Jumps a level\n\nText.\n")
        with without_lychee(), without_node_tool("cspell"):
            code, out = self.profile()
        self.assertEqual(code, 2, "an error outranks a failure")
        self.assertIn("spelling: error (cspell is not installed. Run: npm ci)", out)
        self.assertIn("MD001/heading-increment", out)

    def test_require_turns_a_missing_optional_tool_into_an_error(self):
        self.repo.write("new.md", CLEAN)
        with without_lychee():
            code, out = self.profile("--require", "links")
        self.assertEqual(code, 2, out)
        self.assertIn("links: error (lychee is not installed. Install it from", out)

    def test_the_environment_variable_requires_every_tool(self):
        self.repo.write("new.md", CLEAN)
        with without_lychee(), mock.patch.dict(os.environ, {"QUALITY_REQUIRE_TOOLS": "1"}):
            code, out = self.profile()
        self.assertEqual(code, 2, out)
        self.assertIn("links: error", out)

    def test_an_unknown_name_in_require_is_a_usage_error(self):
        code, out = self.profile("--require", "vale")
        self.assertEqual(code, 2)
        self.assertIn("vale", out)

    def test_nothing_changed_is_said_plainly_and_is_not_a_pass(self):
        with without_lychee():
            code, out = self.profile()
        self.assertEqual(code, 0, out)
        self.assertIn("no Markdown files changed since main", out)
        self.assertIn("spelling: unchecked", out)
        self.assertNotIn(": passed", out)

    def test_no_files_and_no_base_is_a_usage_error(self):
        code, out = self.repo.run("--profile", "markdown")
        self.assertEqual(code, 2)
        self.assertIn("name files to check", out)

    def test_an_unknown_profile_is_a_usage_error(self):
        code, out = self.repo.run("--profile", "prose", "base.md")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", out)

    def test_a_base_that_does_not_exist_is_an_error_not_an_empty_change_set(self):
        code, out = self.repo.run("--profile", "markdown", "--changed-from", "no-such-branch")
        self.assertEqual(code, 2)
        self.assertIn("base reference not found", out)

    def test_named_files_are_checked_without_a_base(self):
        self.repo.write("new.md", "# New\n\nA mispeled wrod here.\n")
        with without_lychee():
            code, out = self.repo.run("--profile", "markdown", "--locale", "en-CA", "new.md")
        self.assertEqual(code, 1, out)
        self.assertIn("preference: skipped: no base", out)

    def test_the_locale_option_decides_which_spellings_are_valid(self):
        self.repo.write("new.md", "# New\n\nThe colour is nice.\n")
        with without_lychee():
            default, _ = self.profile()
            british, out = self.profile("--locale", "en-GB")
        self.assertEqual(default, 1)
        self.assertEqual(british, 0, out)

    def test_a_regional_preference_warns_and_does_not_fail(self):
        self.repo.write("new.md", "# New\n\nThe color is nice.\n")
        with without_lychee():
            code, out = self.profile("--locale", "en-CA")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN", out)
        self.assertIn("spelling: warning (0 failure(s), 1 warning(s))", out)  # P7: no longer "passed"

    def test_a_run_changes_nothing(self):
        self.repo.write("new.md", "# New\n\nA mispeled wrod and a color.\n")
        before = self.repo.git("status", "--porcelain=v1", "-uall")
        path = os.path.join(self.repo.path, "new.md")
        with open(path, encoding="utf-8") as handle:
            contents = handle.read()
        with without_lychee():
            self.profile("--locale", "en-CA")
        self.assertEqual(self.repo.git("status", "--porcelain=v1", "-uall"), before)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), contents)


class LinksInTheProfile(unittest.TestCase):
    """The links check inside the profile, with the real Lychee, offline."""

    def test_a_missing_local_target_fails_the_run(self):
        from quality.tests.support import path_tool
        path_tool("lychee", "see https://lychee.cli.rs/guides/getting-started/")
        node_tool("cspell")
        node_tool("markdownlint-cli2")
        ignore_the_environment_requirement(self)
        repo = Repo(self)
        repo.write("new.md", "# New\n\nSee [the other page](missing.md).\n")
        code, out = repo.run("--profile", "markdown", "--changed-from", "main", "--offline")
        self.assertEqual(code, 1, out)
        self.assertIn("links: failed", out)
        self.assertIn("broken-internal-target", out)

    def test_a_removed_file_is_looked_for_in_unchanged_files_for_local_targets_only(self):
        from quality.tests.support import path_tool
        path_tool("lychee", "see https://lychee.cli.rs/guides/getting-started/")
        node_tool("cspell")
        node_tool("markdownlint-cli2")
        ignore_the_environment_requirement(self)
        repo = Repo(self)
        repo.git("checkout", "-q", "main")
        repo.write("target.md", "# Target\n\nHere.\n")
        repo.write("index.md", "# Index\n\nSee [the target](target.md) and [a site](https://example.invalid/).\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "pages")
        repo.git("checkout", "-q", "-b", "remove")
        os.remove(os.path.join(repo.path, "target.md"))
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "remove the target")
        plan = detect_changes.build_plan(repo.path, base="main")
        links = next(c for c in plan["checks"] if c["id"] == "links")
        self.assertEqual((links["files"], links["localOnlyFiles"]), ([], ["base.md", "index.md"]))
        with tempfile.TemporaryDirectory() as out_dir:
            plan_path = os.path.join(out_dir, "plan.json")
            with open(plan_path, "w", encoding="utf-8") as handle:
                json.dump(plan, handle)
            code, out = repo.run("--profile", "markdown", "--plan", plan_path)
        self.assertEqual(code, 1, out)
        self.assertIn("broken-internal-target", out)
        self.assertNotIn("example.invalid", out.split("== summary ==")[0].split("== links ==")[1].split("links:")[0])


class PlanMode(unittest.TestCase):
    """--plan reads the JSON plan from quality/detect_changes.py; --report and --summary write the results."""

    @classmethod
    def setUpClass(cls):
        node_tool("cspell")
        node_tool("markdownlint-cli2")

    def setUp(self):
        ignore_the_environment_requirement(self)
        self.repo = Repo(self)
        self.out = tempfile.TemporaryDirectory()
        self.addCleanup(self.out.cleanup)

    def path(self, name):
        return os.path.join(self.out.name, name)

    def make_plan(self, edit=None, **options):
        if self.repo.git("status", "--porcelain"):
            self.repo.git("add", "-A")
            self.repo.git("commit", "-q", "-m", "change")
        plan = detect_changes.build_plan(self.repo.path, base="main", **options)
        if edit:
            edit(plan)
        with open(self.path("plan.json"), "w", encoding="utf-8") as handle:
            json.dump(plan, handle)
        return plan

    def run_plan(self, *extra):
        with without_lychee():
            code, out = self.repo.run("--profile", "markdown", "--plan", self.path("plan.json"),
                                      "--report", self.path("report.json"), "--summary", self.path("summary.md"), *extra)
        return code, out

    def report(self):
        with open(self.path("report.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def statuses(self):
        return {c["id"]: c["status"] for c in self.report()["checks"]}

    def test_it_checks_the_planned_files_and_writes_the_report_and_the_summary(self):
        self.repo.write("new.md", "# New\n\nA mispeled wrod.\n")
        plan = self.make_plan()
        code, out = self.run_plan()
        self.assertEqual(code, 1, out)
        report = self.report()
        self.assertEqual((report["result"], report["exitCode"]), ("failed", 1))
        self.assertEqual(report["commit"], plan["head"])
        self.assertEqual(report["scope"]["type"], "changed")
        self.assertEqual(self.statuses(), {"spelling": "failed", "markdown": "passed", "links": "skipped",
                                           "mermaid": "skipped", "accessibility": "skipped"})
        self.assertIn("mispeled", {f.get("word") for f in report["findings"]})
        with open(self.path("summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("### Failed", summary)

    def test_an_empty_plan_checks_nothing_says_so_and_exits_0(self):
        self.make_plan()
        code, out = self.run_plan()
        self.assertEqual(code, 0, out)
        self.assertIn("spelling: unchecked (no Markdown file in scope changed)", out)
        self.assertEqual(self.report()["result"], "unchecked")

    def test_checks_left_out_of_the_plan_are_skipped_with_the_plan_s_reason(self):
        self.repo.write("new.md", CLEAN)
        self.make_plan(checks="spelling")
        code, out = self.run_plan()
        self.assertEqual(code, 0, out)
        self.assertIn("Markdown structure: skipped (not selected by the checks input)", out)
        self.assertEqual(self.statuses()["markdown"], "skipped")

    def test_a_plan_with_another_schema_or_profile_is_an_error(self):
        for edit in (lambda p: p.update(schemaVersion=2), lambda p: p.update(profile="site")):
            self.make_plan(edit=edit)
            code, out = self.run_plan()
            self.assertEqual(code, 2, out)
            self.assertIn("plan", out)

    def test_a_plan_cannot_be_combined_with_a_base_or_named_files(self):
        self.make_plan()
        for extra in (("--changed-from", "main"), ("base.md",)):
            code, out = self.run_plan(*extra)
            self.assertEqual(code, 2, out)

    def test_a_missing_tool_is_an_error_in_the_report_too(self):
        self.repo.write("new.md", CLEAN)
        self.make_plan()
        with without_node_tool("cspell"):
            code, out = self.run_plan()
        self.assertEqual(code, 2, out)
        report = self.report()
        self.assertEqual((report["result"], report["exitCode"]), ("error", 2))
        spelling = next(c for c in report["checks"] if c["id"] == "spelling")
        self.assertIn("cspell is not installed", spelling["reason"])

    def test_a_regional_preference_on_an_added_line_is_a_warning_in_the_report(self):
        self.repo.write("new.md", "# New\n\nThe color is nice.\n")
        self.make_plan()
        code, out = self.run_plan("--locale", "en-CA")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.statuses()["spelling"], "warning")
        self.assertEqual(self.report()["locale"], "en-CA")

    def test_the_summary_is_appended_to_not_overwritten(self):
        with open(self.path("summary.md"), "w", encoding="utf-8") as handle:
            handle.write("earlier step\n")
        self.make_plan()
        self.run_plan()
        with open(self.path("summary.md"), encoding="utf-8") as handle:
            self.assertTrue(handle.read().startswith("earlier step\n"))

    def test_the_report_also_works_without_a_plan(self):
        self.repo.write("new.md", CLEAN)
        with without_lychee():
            code, out = self.repo.run("--profile", "markdown", "--changed-from", "main",
                                      "--report", self.path("report.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.report()["scope"]["type"], "changed")
        self.assertEqual(self.statuses()["spelling"], "passed")


class PrintConfig(unittest.TestCase):
    def setUp(self):
        ignore_the_environment_requirement(self)
        self.repo = Repo(self)

    def show(self, *extra):
        code, out = self.repo.run("--profile", "markdown", "--print-config", *extra)
        self.assertEqual(code, 0, out)
        return out

    def test_it_names_the_profile_the_checks_and_which_are_required(self):
        out = self.show()
        self.assertIn("profile: markdown", out)
        self.assertIn("spelling (required), Markdown structure (required), links (optional)", out)

    def test_it_says_where_the_locale_came_from(self):
        self.assertIn("locale: en-US (default)", self.show())
        self.assertIn("locale: en-GB (from --locale)", self.show("--locale", "en-GB"))
        self.repo.write("cspell.json", '{"language": "en-CA"}')
        self.assertIn("locale: en-CA (from the repository's cspell file)", self.show())
        self.assertIn("locale: en-US (from --locale)", self.show("--locale", "en-US"))

    def test_it_says_what_the_regional_preference_does(self):
        self.assertIn("regional preference: not applicable for en-US", self.show())
        self.assertIn("regional preference: warns on added lines (en-CA)", self.show("--locale", "en-CA"))
        self.assertIn("regional preference: warns on every line (en-CA)",
                      self.show("--locale", "en-CA", "--preference", "all"))
        self.assertIn("regional preference: off", self.show("--locale", "en-CA", "--preference", "off"))

    def test_it_names_the_configuration_files_it_reads_and_which_are_the_repository_s(self):
        out = self.show()
        self.assertIn("markdownlint: quality/config/markdownlint/baseline.jsonc (shared baseline; "
                      "this repository has none)", out)
        self.assertIn("lychee: quality/config/lychee/lychee.toml (shared; this repository has none)", out)
        self.assertIn("cspell: quality/config/cspell/en-US.json (shared)", out)
        self.repo.write(".markdownlint-cli2.jsonc", "{}")
        self.repo.write("lychee.toml", "")
        self.repo.write("cspell.json", "{}")
        out = self.show("--locale", "en-CA")
        self.assertIn("markdownlint: .markdownlint-cli2.jsonc (this repository's own)", out)
        self.assertIn("lychee: lychee.toml (this repository's own)", out)
        self.assertIn("cspell: quality/config/cspell/en-CA.json (shared), cspell.json (this repository's own), "
                      "quality/config/cspell/prefer-en-CA.json (shared, regional preference pass)", out)

    def test_it_lists_the_word_lists_and_which_the_repository_switches_on(self):
        out = self.show()
        self.assertIn("baseline-accessibility, baseline-ai-ml, baseline-government, baseline-open-source", out)
        self.assertIn("enabled by this repository: none", out)
        self.repo.write("cspell.json", '{"dictionaries": ["baseline-ai-ml"] // comments are allowed\n}')
        self.assertIn("enabled by this repository: baseline-ai-ml", self.show())

    def test_it_says_what_the_profile_does_not_do(self):
        out = self.show()
        self.assertIn("not in this profile: prose style (no prose linter was chosen", out)

    def test_it_reports_tool_versions_from_the_installed_packages(self):
        node_tool("cspell")
        with open(os.path.join(str(ROOT), "package.json"), encoding="utf-8") as handle:
            pinned = json.load(handle)["devDependencies"]
        out = self.show()
        self.assertIn("cspell: %s" % pinned["cspell"], out)
        self.assertIn("@cspell/dict-en-ca: %s" % pinned["@cspell/dict-en-ca"], out)
        self.assertIn("markdownlint-cli2: %s" % pinned["markdownlint-cli2"], out)
        self.assertRegex(out, r"python: 3\.\d+\.\d+")

    def test_a_missing_tool_is_shown_as_missing_and_nothing_fails(self):
        with without_lychee(), mock.patch("quality.tools.node_tool", return_value=None):
            out = self.show()
        self.assertIn("lychee: not installed (optional)", out)
        self.assertIn("cspell: not installed (required; run npm ci)", out)

    def test_it_runs_no_check(self):
        refuse = AssertionError("--print-config must not run a check")
        with mock.patch("quality.check_spelling.check", side_effect=refuse), \
                mock.patch("quality.check_markdown.check", side_effect=refuse), \
                mock.patch("quality.check_links.check", side_effect=refuse), without_lychee():
            self.show()


class RunsAsAScript(unittest.TestCase):
    def test_the_file_runs_from_another_repository_by_path(self):
        node_tool("cspell")
        with tempfile.TemporaryDirectory() as directory:
            done = subprocess.run([sys.executable, str(ROOT / "quality" / "run.py"), "--profile", "markdown",
                                   "--print-config"], cwd=directory, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("profile: markdown", done.stdout)
        self.assertIn(str(ROOT), done.stdout)


if __name__ == "__main__":
    unittest.main()
