"""Keep the repository and the installable section aligned on prior lessons."""
import unittest

from quality.tests.support import ROOT


class TestAgentGuidance(unittest.TestCase):
    def test_review_and_application_are_required(self):
        for name in ("AGENTS.md", "AGENTS-section.md"):
            with self.subTest(name=name):
                text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
                for requirement in ("Before starting work", "prior lessons", "current decisions",
                                    "cite the lesson", "decision or check", "none applies"):
                    self.assertIn(requirement, text)
