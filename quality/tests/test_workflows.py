# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The workflow files against quality/docs/phase-3-design.md, sections 2, 3, 8 and 9.

Structure is read with quality/tests/yamlsubset.py, which refuses any YAML it does not
understand. actionlint (owner decision P3) checks the real syntax and expressions: skipped when it
is not installed, a failure under QUALITY_REQUIRE_TOOLS=1.
"""
import glob
import os
import re
import subprocess
import unittest

from quality.tests import yamlsubset
from quality.tests.support import ROOT, path_tool

WORKFLOWS = os.path.join(str(ROOT), ".github", "workflows")
REUSABLE = os.path.join(WORKFLOWS, "docs-quality.yml")
CI = os.path.join(WORKFLOWS, "ci.yml")
EXAMPLE = os.path.join(str(ROOT), "quality", "examples", "docs-quality-caller.yml")
FILES = sorted(glob.glob(os.path.join(WORKFLOWS, "*.yml"))) + [EXAMPLE]
PINNED = re.compile(r"^(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)@(?P<sha>[0-9a-f]{40})$")
RELEASE = re.compile(r"#\s*(?P<release>v\d+\.\d+\.\d+)\s*$")
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<target>\S+)(?P<rest>.*)$")
README = os.path.join(str(ROOT), "quality", "README.md")


def text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def load(path):
    return yamlsubset.load(text(path))


def jobs(document):
    return document["jobs"].items()


def steps(document):
    for _, job in jobs(document):
        for step in job.get("steps") or ():
            yield step


def readme_table(heading, first_column):
    """Rows of the first table under the README heading whose header starts with first_column."""
    section = text(README).split("\n## " + heading + "\n", 1)[1].split("\n## ", 1)[0]
    rows, inside = [], False
    for line in section.splitlines():
        if line.startswith("| " + first_column + " |"):
            inside = True
            continue
        if inside and line.startswith("|---"):
            continue
        if inside and line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        elif inside:
            break
    return rows


def first_code_span(cell):
    match = re.search(r"`([^`]*)`", cell)
    return match.group(1) if match else None


class SubsetReader(unittest.TestCase):
    def test_it_reads_the_block_style_the_workflows_use(self):
        document = yamlsubset.load(
            "# comment\nname: x # trailing\non:\n  pull_request:\n  workflow_dispatch:\njobs:\n  a:\n"
            "    steps:\n      - uses: o/r@x # v1.0.0\n        with:\n          k: 'it''s'\n      - run: |\n"
            "          echo \"$A\"\n\n          echo b\n        env:\n          A: \"q\"\n")
        self.assertEqual(document["name"], "x")
        self.assertEqual(document["on"], {"pull_request": None, "workflow_dispatch": None})
        first, second = document["jobs"]["a"]["steps"]
        self.assertEqual(first, {"uses": "o/r@x", "with": {"k": "it's"}})
        self.assertEqual(second, {"run": "echo \"$A\"\n\necho b\n", "env": {"A": "q"}})

    def test_it_refuses_what_it_does_not_understand(self):
        for source in ("a: [1, 2]\n", "a: {b: c}\n", "a: &x 1\n", "a: *x\n", "a: !tag 1\n", "a: >\n  folded\n",
                       "---\na: 1\n", "a: 1\na: 2\n", "a:\n\tb: 1\n", "a: b: c\n", "a: 'x' 'y'\n", "a: \"\\n\"\n",
                       "a: 1\n    b: 2\n"):
            with self.assertRaises(yamlsubset.YamlError, msg=repr(source)):
                yamlsubset.load(source)


class EveryWorkflow(unittest.TestCase):
    """Section 8 rules, applied to every workflow in this repository and the example caller."""

    def test_the_files_exist_carry_spdx_lines_and_are_read_by_the_subset_reader(self):
        self.assertEqual([os.path.basename(f) for f in FILES], ["ci.yml", "docs-quality.yml", "docs-quality-caller.yml"])
        for path in FILES:
            self.assertTrue(text(path).startswith("# SPDX-FileCopyrightText: 2026 CivicActions\n"
                                                  "# SPDX-License-Identifier: "), path)
            self.assertIsInstance(load(path), dict, path)

    def test_every_action_is_pinned_to_a_full_commit_with_its_release_named(self):
        seen = {}
        for path in FILES:
            for number, line in enumerate(text(path).splitlines(), 1):
                found = USES_LINE.match(line)
                if not found or found.group("target").startswith("./"):
                    continue
                where = "%s:%d" % (os.path.basename(path), number)
                target = found.group("target")
                if path == EXAMPLE and target.endswith("@REVIEWED_COMMIT_SHA"):
                    continue
                pinned, release = PINNED.match(target), RELEASE.search(found.group("rest"))
                self.assertTrue(pinned, "%s: %s is not pinned to a 40-character commit" % (where, target))
                self.assertTrue(release, "%s: name the release in a comment, for example # v1.2.3" % where)
                action = pinned.group("action")
                self.assertEqual(seen.setdefault(action, (pinned.group("sha"), release.group("release"))),
                                 (pinned.group("sha"), release.group("release")),
                                 "%s: %s is pinned differently elsewhere" % (where, action))

    def test_the_only_permission_anywhere_is_contents_read(self):
        for path in FILES:
            document = load(path)
            allowed = {"contents": "read"}
            if "permissions" in document:
                self.assertEqual(document["permissions"], allowed, path)
            for name, job in jobs(document):
                self.assertIn("permissions", job, "%s: job %s must declare its permissions" % (path, name))
                self.assertEqual(job["permissions"], allowed, "%s: job %s" % (path, name))

    def test_no_trigger_runs_with_more_trust_or_on_a_timer(self):
        for path in FILES:
            triggers = load(path)["on"]
            self.assertIsInstance(triggers, dict, path)
            for refused in ("pull_request_target", "workflow_run", "schedule", "push"):
                self.assertNotIn(refused, triggers, path)

    def test_no_expression_is_written_into_a_shell_script(self):
        for path in FILES:
            for step in steps(load(path)):
                if "run" in step:
                    self.assertNotIn("${{", step["run"], "%s: %s" % (path, step.get("name")))

    def test_no_secret_is_declared_passed_or_read(self):
        for path in FILES:
            self.assertNotRegex(text(path), r"\bsecrets\s*[.:]", path)

    def test_every_checkout_drops_its_credentials(self):
        for path in FILES:
            for step in steps(load(path)):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    self.assertEqual((step.get("with") or {}).get("persist-credentials"), "false",
                                     "%s: %s" % (path, step.get("name")))

    def test_every_job_that_runs_steps_has_a_timeout_and_a_fixed_runner(self):
        for path in FILES:
            for name, job in jobs(load(path)):
                if "steps" in job:
                    self.assertIn("timeout-minutes", job, "%s: %s" % (path, name))
                    self.assertEqual(job["runs-on"], "ubuntu-24.04", "%s: %s" % (path, name))

    def test_actionlint_finds_nothing(self):
        # actionlint 1.7.12, and its main branch on 2026-12-11, does not know job.workflow_repository
        # and job.workflow_sha, which GitHub's contexts reference documents and D4 relies on. Exactly
        # those two messages are ignored; any other finding fails.
        known_gap = r'^property "workflow_(repository|sha)" is not defined in object type \{check_run_id: number;'
        actionlint = path_tool("actionlint", "python3 quality/install_tool.py actionlint --dest <directory on PATH>")
        done = subprocess.run([actionlint, "-no-color", "-ignore", known_gap] + FILES, cwd=str(ROOT),
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class ReusableWorkflow(unittest.TestCase):
    """docs-quality.yml: the interface in section 2 and the D4 checkout in section 3."""

    @classmethod
    def setUpClass(cls):
        cls.document = load(REUSABLE)
        cls.call = cls.document["on"]["workflow_call"]
        ((_, cls.job),) = jobs(cls.document)

    def test_it_is_only_ever_called_by_another_workflow(self):
        self.assertEqual(list(self.document["on"]), ["workflow_call"])
        self.assertNotIn("concurrency", self.document)
        self.assertNotIn("concurrency", self.job)

    def test_every_input_matches_the_readme_table_and_has_a_description(self):
        rows = readme_table("Reusable workflow", "Input")
        self.assertEqual([first_code_span(r[0]) for r in rows], list(self.call["inputs"]))
        for name_cell, kind, required, default, _ in rows:
            name = first_code_span(name_cell)
            declared = self.call["inputs"][name]
            self.assertTrue(declared.get("description"), name)
            self.assertEqual(declared["type"], kind, name)
            self.assertEqual(declared.get("required"), "true" if required == "yes" else "false", name)
            expected = None if default == "none" else first_code_span(default)
            expected = "" if expected == '""' else expected
            self.assertEqual(declared.get("default"), expected, name)

    def test_every_output_matches_the_readme_table_and_comes_from_the_job(self):
        rows = readme_table("Reusable workflow", "Output")
        self.assertEqual([first_code_span(r[0]) for r in rows], list(self.call["outputs"]))
        for name, output in self.call["outputs"].items():
            self.assertTrue(output.get("description"), name)
            self.assertEqual(output["value"], "${{ jobs.check.outputs.%s }}" % name)
            self.assertIn(name, self.job["outputs"])

    def test_every_input_reaches_ci_py_through_the_environment(self):
        for name in self.call["inputs"]:
            variable = "QUALITY_" + name.upper().replace("-", "_")
            self.assertEqual(self.job["env"].get(variable), "${{ inputs.%s }}" % name, name)

    def test_the_first_step_checks_out_ai_baseline_at_the_calling_revision(self):
        first = self.job["steps"][0]
        self.assertTrue(first["uses"].startswith("actions/checkout@"))
        self.assertEqual(first["with"], {"repository": "${{ job.workflow_repository }}", "ref": "${{ job.workflow_sha }}",
                                         "path": "baseline", "persist-credentials": "false"})
        prepare = self.job["steps"][1]
        self.assertEqual(prepare["env"], {"QUALITY_WORKFLOW_SHA": "${{ job.workflow_sha }}"})
        self.assertIn("ci.py prepare", prepare["run"])

    def test_the_job_timeout_comes_from_the_input_within_its_range(self):
        self.assertIn("inputs.timeout-minutes", self.job["timeout-minutes"])

    def test_a_check_that_did_not_finish_reports_an_error_not_an_empty_result(self):
        self.assertEqual(self.job["outputs"]["result"], "${{ steps.run.outputs.result || 'error' }}")
        self.assertEqual(self.job["outputs"]["exit-code"], "${{ steps.run.outputs.exit-code || '2' }}")

    def test_the_report_and_the_cache_are_kept_even_when_the_checks_fail(self):
        by_use = {step.get("uses", "").split("@")[0]: step for step in self.job["steps"]}
        self.assertTrue(by_use["actions/upload-artifact"]["if"].startswith("always()"))
        self.assertEqual(by_use["actions/upload-artifact"]["with"]["retention-days"], "7")
        self.assertTrue(by_use["actions/cache/save"]["if"].startswith("always()"))
        self.assertNotIn("actions/cache", by_use, "use the separate restore and save actions")


class OwnChecks(unittest.TestCase):
    """ci.yml: ai-baseline's own pull request checks (section 9, owner decision P6)."""

    def test_it_runs_on_pull_requests_and_by_hand_only(self):
        document = load(CI)
        self.assertEqual(list(document["on"]), ["pull_request", "workflow_dispatch"])
        self.assertEqual(document["concurrency"], {"group": "ci-${{ github.ref }}", "cancel-in-progress": "true"})

    def test_the_tests_run_on_the_oldest_supported_python_with_every_tool_required(self):
        job = load(CI)["jobs"]["tests"]
        python = [s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python@")]
        self.assertEqual(python[0]["with"]["python-version"], "3.9")
        last = job["steps"][-1]
        self.assertEqual(last["env"], {"QUALITY_REQUIRE_TOOLS": "1"})
        self.assertIn("unittest discover -s quality/tests -t .", last["run"])

    def test_the_documents_are_checked_by_this_pull_request_s_own_reusable_workflow(self):
        job = load(CI)["jobs"]["docs"]
        self.assertEqual(job["uses"], "./.github/workflows/docs-quality.yml")
        self.assertEqual(job["with"], {"profile": "markdown", "locale": "en-US", "paths": "!quality/fixtures/**"})


class ExampleCaller(unittest.TestCase):
    def test_it_is_public_domain_and_must_be_pinned_by_whoever_copies_it(self):
        self.assertIn("SPDX-License-Identifier: CC0-1.0", text(EXAMPLE))
        job = load(EXAMPLE)["jobs"]["docs"]
        self.assertEqual(job["uses"], "mgifford/ai-baseline/.github/workflows/docs-quality.yml@REVIEWED_COMMIT_SHA")
        self.assertEqual(job["with"]["profile"], "markdown")


if __name__ == "__main__":
    unittest.main()
