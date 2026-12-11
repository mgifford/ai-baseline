# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""quality/ci.py: the steps the reusable workflow runs (quality/docs/phase-3-design.md, sections 2, 5 and 8).

The workflow passes every input and event field through environment variables; these tests set
the same variables. They cover input validation, the choice of base and head for each event,
pausing workflow commands around repository text, and the step outputs.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from quality import ci, tools
from quality.tests.support import GitRepo, node_tool

VALID = {"QUALITY_PROFILE": "markdown", "QUALITY_LOCALE": "", "QUALITY_CHECKS": "", "QUALITY_PATHS": "",
         "QUALITY_EXTERNAL_LINKS": "true", "QUALITY_REPORT_NAME": "docs-quality-report",
         "QUALITY_TIMEOUT_MINUTES": "15"}


class Inputs(unittest.TestCase):
    def test_the_defaults_are_accepted(self):
        inputs = ci.read_inputs(VALID)
        self.assertEqual((inputs.profile, inputs.locale, inputs.checks, inputs.external_links, inputs.report_name,
                          inputs.timeout_minutes), ("markdown", "", ("spelling", "markdown", "links"), True,
                                                    "docs-quality-report", 15))

    def test_each_bad_value_is_refused_and_the_message_names_the_input(self):
        cases = {"QUALITY_PROFILE": ["", "site"], "QUALITY_LOCALE": ["fr-FR", "en-ca"], "QUALITY_CHECKS": ["vale", ","],
                 "QUALITY_PATHS": ["../x", "[ab].md"], "QUALITY_EXTERNAL_LINKS": ["yes", ""],
                 "QUALITY_REPORT_NAME": ["", "a/b", "x" * 65, "a b"], "QUALITY_TIMEOUT_MINUTES": ["0", "61", "ten", "1.5"]}
        for name, values in cases.items():
            label = name[len("QUALITY_"):].lower().replace("_", "-")
            for value in values:
                with self.assertRaises(ci.InputError, msg="%s=%r" % (name, value)) as caught:
                    ci.read_inputs(dict(VALID, **{name: value}))
                self.assertIn(label, str(caught.exception))

    def test_every_problem_is_reported_at_once(self):
        with self.assertRaises(ci.InputError) as caught:
            ci.read_inputs(dict(VALID, QUALITY_LOCALE="fr-FR", QUALITY_TIMEOUT_MINUTES="0"))
        self.assertIn("locale", str(caught.exception))
        self.assertIn("timeout-minutes", str(caught.exception))


class PullRequestRange(unittest.TestCase):
    """A pull_request run checks out GitHub's merge commit: first parent the base tip, second the pull request head."""

    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("a.md")
        self.repo.commit("base")
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.write("b.md")
        self.head = self.repo.commit("feature")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("c.md", "# C\n\nMoved on.\n")
        self.base_tip = self.repo.commit("main moves on")
        self.repo.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff",
                      "-m", "merge", "feature")
        self.merge = self.repo.sha()

    def test_a_pull_request_compares_the_merge_commit_with_its_first_parent(self):
        base, head, reason = ci.choose_range("pull_request", self.head, self.repo.path)
        self.assertEqual((base, head), (self.base_tip, self.merge))
        self.assertIsNone(reason)

    def test_a_second_parent_that_is_not_the_pull_request_head_falls_back_to_full(self):
        base, head, reason = ci.choose_range("pull_request", "f" * 40, self.repo.path)
        self.assertIsNone(base)
        self.assertIn("second parent", reason)

    def test_a_pull_request_checkout_that_is_not_a_merge_commit_falls_back_to_full(self):
        self.repo.git("checkout", "-q", "feature")
        base, head, reason = ci.choose_range("pull_request", self.head, self.repo.path)
        self.assertIsNone(base)
        self.assertIn("not a merge commit", reason)

    def test_other_events_check_everything_and_say_why(self):
        for event in ("push", "workflow_dispatch", "schedule", ""):
            base, head, reason = ci.choose_range(event, "", self.repo.path)
            self.assertIsNone(base)
            self.assertEqual(head, self.merge)
            self.assertIn("every Markdown file in scope", reason)


class WorkflowCommands(unittest.TestCase):
    def test_commands_are_paused_with_a_fresh_token_and_resumed(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            for _ in range(2):
                with ci.commands_paused(out):
                    out.write("::set-output name=result::passed\n")
        lines = out.getvalue().splitlines()
        first, second = lines[0], lines[3]
        self.assertTrue(first.startswith("::stop-commands::"))
        token = first[len("::stop-commands::"):]
        self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertEqual(lines[2], "::%s::" % token)
        self.assertNotEqual(second, first, "each pause needs a new token")

    def test_outside_github_actions_nothing_extra_is_printed(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            with ci.commands_paused(out):
                out.write("text\n")
        self.assertEqual(out.getvalue(), "text\n")


class Outputs(unittest.TestCase):
    def test_outputs_are_written_as_name_value_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "output")
            ci.set_outputs({"result": "passed", "exit-code": "0"}, {"GITHUB_OUTPUT": path})
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "result=passed\nexit-code=0\n")

    def test_a_value_outside_the_fixed_character_set_is_refused(self):
        for value in ("a\nb=c", "x y", "a;b"):
            with self.assertRaises(ValueError, msg=value):
                ci.set_outputs({"result": value}, {"GITHUB_OUTPUT": os.devnull})


class Steps(unittest.TestCase):
    """prepare, plan and run end to end in a temporary repository, as the workflow calls them."""

    def setUp(self):
        self.repo = GitRepo(self)
        self.repo.write("README.md")
        self.repo.commit("base")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(VALID, GITHUB_OUTPUT=os.path.join(self.tmp.name, "output"),
                        GITHUB_STEP_SUMMARY=os.path.join(self.tmp.name, "step-summary.md"),
                        QUALITY_OUT=os.path.join(self.tmp.name, "out"), GITHUB_EVENT_NAME="workflow_dispatch",
                        GITHUB_REPOSITORY="owner/repo", QUALITY_WORKFLOW_REPOSITORY="mgifford/ai-baseline",
                        QUALITY_PR_HEAD_SHA="", GITHUB_ACTIONS="")

    def step(self, name, **env):
        out = io.StringIO()
        variables = dict(self.env, **env)
        with mock.patch.dict(os.environ, variables), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = ci.main([name], cwd=self.repo.path)
        return code, out.getvalue()

    def outputs(self):
        with open(self.env["GITHUB_OUTPUT"], encoding="utf-8") as handle:
            return dict(line.split("=", 1) for line in handle.read().splitlines())

    def summary(self):
        with open(self.env["GITHUB_STEP_SUMMARY"], encoding="utf-8") as handle:
            return handle.read()

    def test_prepare_accepts_a_matching_revision_and_sets_the_report_name(self):
        revision = ci.git_head(str(tools.ROOT))
        code, out = self.step("prepare", QUALITY_WORKFLOW_SHA=revision)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.outputs()["report-name"], "docs-quality-report")
        self.assertIn(revision, out)

    def test_prepare_refuses_a_revision_that_differs_from_the_workflow_s(self):
        code, out = self.step("prepare", QUALITY_WORKFLOW_SHA="0" * 40)
        self.assertEqual(code, 2, out)
        self.assertIn("could not run", self.summary())
        self.assertIn("job.workflow\\_sha", self.summary())

    def test_prepare_refuses_bad_inputs_and_says_which(self):
        code, out = self.step("prepare", QUALITY_WORKFLOW_SHA=ci.git_head(str(tools.ROOT)), QUALITY_LOCALE="fr-FR")
        self.assertEqual(code, 2, out)
        self.assertIn("locale", self.summary())

    def test_plan_writes_the_plan_and_the_outputs_that_decide_the_installs(self):
        code, out = self.step("plan")
        self.assertEqual(code, 0, out)
        outputs = self.outputs()
        self.assertEqual((outputs["scope"], outputs["needs-node"], outputs["needs-lychee"], outputs["links-online"]),
                         ("full", "true", "true", "true"))
        with open(os.path.join(self.env["QUALITY_OUT"], "plan.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["scope"], "full")
        self.assertIn("Plan: profile markdown, full scope", out)

    def test_plan_without_external_links_needs_no_cache(self):
        self.step("plan", QUALITY_EXTERNAL_LINKS="false")
        self.assertEqual(self.outputs()["links-online"], "false")

    def test_plan_that_would_check_nothing_is_an_error_and_installs_nothing(self):
        code, out = self.step("plan", QUALITY_PATHS="nothing/**")
        self.assertEqual(code, 2, out)
        self.assertEqual((self.outputs()["needs-node"], self.outputs()["needs-lychee"]), ("false", "false"))
        self.assertIn("would check nothing", self.summary())

    def test_run_without_a_plan_is_an_error_with_outputs(self):
        code, out = self.step("run")
        self.assertEqual(code, 2, out)
        self.assertEqual((self.outputs()["result"], self.outputs()["exit-code"]), ("error", "2"))

    def test_plan_then_run_checks_and_reports(self):
        node_tool("cspell")
        node_tool("markdownlint-cli2")
        self.step("plan", QUALITY_CHECKS="spelling,markdown")
        code, out = self.step("run", QUALITY_CHECKS="spelling,markdown")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.outputs()["result"], self.outputs()["exit-code"]), ("passed", "0"))
        self.assertIn("## Documentation quality: passed", self.summary())
        for name in ("plan.json", "report.json", "summary.md"):
            self.assertTrue(os.path.exists(os.path.join(self.env["QUALITY_OUT"], name)), name)

    def test_run_requires_every_selected_tool(self):
        node_tool("cspell")
        self.step("plan", QUALITY_CHECKS="spelling")
        with mock.patch("quality.tools.node_tool", return_value=None):
            code, out = self.step("run", QUALITY_CHECKS="spelling")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.outputs()["result"], "error")

    def test_an_unknown_step_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            ci.main(["deploy"])


if __name__ == "__main__":
    unittest.main()
