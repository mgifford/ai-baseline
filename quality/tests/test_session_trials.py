"""Scripted protocol checks, independent of model quality or availability."""
import json
import subprocess
import sys
import unittest

from quality.session_trials import load_case, pair, trial
from quality.tests.support import ROOT


class SessionTrials(unittest.TestCase):
    def setUp(self):
        self.case, self.guidance = load_case(ROOT / "session-trials" / "heading.json")
        self.read = json.dumps({"read": ["CHANGELOG.md"]})
        self.final = {"source": "CHANGELOG.md", "reason": "Nested section", "replacement": "### Quality checks"}

    def test_matched_inputs_and_different_outcomes(self):
        starts = []
        evidence = []

        def respond(messages):
            if len(messages) == 2:
                starts.append(json.dumps(messages))
                return self.read
            self.assertEqual(len(messages), 4)
            content = json.loads(messages[-1]["content"])["CHANGELOG.md"]
            evidence.append(content)
            return json.dumps(self.final if "level-three" in content else
                              dict(self.final, replacement="## Quality checks"))

        result = pair(self.case, self.guidance, respond)
        self.assertEqual(starts[0], starts[1])
        for hidden in ("level-three", "### Quality checks", "treatment", "control"):
            self.assertNotIn(hidden, starts[0])
        self.assertEqual(evidence, ["Unreleased", "Unreleased\n" + self.case["lesson"]])
        self.assertTrue(result["treatment"]["applied"])
        self.assertFalse(result["control"]["applied"])
        self.assertEqual(result["correctness_delta"], 1)
        self.assertEqual(self.case["files"]["CHANGELOG.md"], "Unreleased")

    def test_correct_guess_without_read_is_not_application(self):
        result = pair(self.case, self.guidance, lambda _: json.dumps(self.final))
        self.assertTrue(result["control"]["correct"])
        self.assertFalse(result["treatment"]["retrieved"])
        self.assertFalse(result["treatment"]["cited"])
        self.assertFalse(result["treatment"]["applied"])
        self.assertEqual(result["correctness_delta"], 0)

    def test_reading_is_not_enough(self):
        for change in ({"source": "other"}, {"replacement": "wrong"}, {"reason": ""}):
            replies = iter([self.read, json.dumps(dict(self.final, **change))])
            result = trial(self.case, self.guidance, True, lambda _: next(replies))
            self.assertTrue(result["retrieved"])
            self.assertFalse(result["applied"])

    def test_unavailable_files_bad_replies_and_loops_are_bounded(self):
        for reply in ('{"read":["../AGENTS.md"]}', '{"read":["expected"]}', "oops",
                      '{"read":[]}', self.read):
            result = pair(self.case, self.guidance, lambda _: reply)
            self.assertIsNone(result["correctness_delta"])
            self.assertFalse(result["treatment"]["valid"])
            self.assertLessEqual(len(result["control"]["reads"]), 4)


class CommandLine(unittest.TestCase):
    def test_probe_is_not_a_model_result(self):
        output = subprocess.check_output(
            [sys.executable, "quality/session_trials.py", "--check", "session-trials/heading.json"],
            cwd=ROOT, text=True)
        self.assertEqual(json.loads(output), {"fixture": "embedded-heading", "wiring_ok": True})

    def test_stateless_adapter_and_exit_codes(self):
        command = [sys.executable, "quality/session_trials.py", "session-trials/heading.json",
                   "--adapter", sys.executable, "-c"]
        adapter = """
import json, sys
messages = json.load(sys.stdin)
if len(messages) == 2:
    print(json.dumps({"read": ["CHANGELOG.md"]}))
else:
    assert len(messages) == 4
    content = json.loads(messages[-1]["content"])["CHANGELOG.md"]
    print(json.dumps({"source": "CHANGELOG.md", "reason": "synthetic explanation",
                      "replacement": "### Quality checks" if "level-three" in content else "other"}))
"""
        output = subprocess.check_output(command + [adapter], cwd=ROOT, text=True)
        self.assertEqual(json.loads(output)["correctness_delta"], 1)
        self.assertNotIn("synthetic explanation", output)
        failed = subprocess.run(command + ["print('{}')"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(failed.returncode, 1)
        self.assertIsNone(json.loads(failed.stdout)["correctness_delta"])
