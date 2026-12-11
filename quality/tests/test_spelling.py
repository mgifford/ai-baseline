# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regional spelling fixtures (plan step 2.2), written before the shared configuration.

Each expectation below says what the shared configuration must do with a fixture.
Run with:  python3 -m unittest discover -s quality/tests -t .

Facts about the dictionaries are marked FACT. They were observed on 2026-12-11 with
cspell 10.7.0 and @cspell/dict-en-ca 1.0.69. If an upgrade changes one, a test fails
and the regional preference mechanism has to be reviewed before the pin moves.
"""
import json
import tempfile
import unittest
from pathlib import Path

from quality.tests.support import CONFIG, FIXTURES, ROOT, cspell_issues, words

SPELLING = FIXTURES / "spelling"
RELATIVE = SPELLING.relative_to(ROOT)
LOCALES = ("en-CA", "en-US", "en-GB")
PROSE = ("prose-en-CA.md", "prose-en-US.md", "prose-misspelled.md")
MISSPELLED = {"recieve", "seperate", "zzzzword"}

# Validity pass: which words a locale's configuration rejects in each fixture.
# FACT: the en-CA dictionary accepts American and Canadian spellings of color, behavior,
# center, defense and neighbor alike. It rejects only "traveled" here (Canadian is "travelled").
VALIDITY = {
    ("prose-en-CA.md", "en-CA"): set(),
    ("prose-en-CA.md", "en-US"): {"colour", "behaviour", "defence", "travelled", "neighbour"},
    ("prose-en-CA.md", "en-GB"): set(),
    ("prose-en-US.md", "en-CA"): {"traveled"},
    ("prose-en-US.md", "en-US"): set(),
    ("prose-en-US.md", "en-GB"): {"behavior", "defense", "traveled", "neighbor", "theater"},
    ("prose-misspelled.md", "en-CA"): MISSPELLED,
    ("prose-misspelled.md", "en-US"): MISSPELLED,
    ("prose-misspelled.md", "en-GB"): MISSPELLED,
}

# Preference pass for en-CA: American spellings that a Canadian repository would rather not
# see in new prose. Misspellings and "traveled" are the validity pass's business, not this one.
# "gray" and "catalog" are in the fixture on purpose: they are ambiguous, so the list leaves them out.
PREFERRED_AGAINST_IN_US_PROSE = {
    "color", "center", "behavior", "defense", "neighbor", "theater",
}


def fixture(name):
    return RELATIVE / name


def locale_config(locale):
    return CONFIG / "cspell" / ("%s.json" % locale)


class ValidityByLocale(unittest.TestCase):
    """Spelling validity: a misspelling fails, and each locale accepts its own spellings."""

    @classmethod
    def setUpClass(cls):
        files = [fixture(name) for name in PROSE]
        cls.issues = {locale: cspell_issues([locale_config(locale)], files) for locale in LOCALES}

    def test_each_fixture_gives_the_expected_words_in_each_locale(self):
        for (name, locale), expected in sorted(VALIDITY.items()):
            with self.subTest(fixture=name, locale=locale):
                self.assertEqual(expected, words(self.issues[locale], fixture(name)))


class DictionaryFacts(unittest.TestCase):
    """What the dictionaries and cspell do, recorded so a later change is noticed."""

    @classmethod
    def setUpClass(cls):
        cls.issues = cspell_issues([locale_config("en-CA")], [fixture("prose-en-CA.md"), fixture("prose-en-US.md")])

    def test_fact_en_ca_dictionary_does_not_reject_color(self):
        # FACT: the answer to "does the en-CA dictionary reject color?" is no. It accepts
        # color and colour, so a Canadian preference cannot come from the dictionary.
        for word in ("color", "colour", "behavior", "behaviour", "center", "centre", "defense", "defence"):
            with self.subTest(word=word):
                self.assertNotIn(word, words(self.issues, fixture("prose-en-US.md")) | words(self.issues, fixture("prose-en-CA.md")))

    def test_fact_language_en_ca_without_the_import_loads_no_english_dictionary(self):
        # FACT: setting language to en-CA alone does not load a dictionary. Ordinary words are unknown.
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "alone.json"
            config.write_text(json.dumps({"version": "0.2", "language": "en-CA"}))
            text = Path(folder) / "plain.md"
            text.write_text("We like to probe how the neighbor walked home.\n")
            found = words(cspell_issues([config], [text], cwd=folder), "plain.md")
        self.assertEqual({"like", "probe", "neighbor", "walked"}, found)

    def test_fact_cspell_hides_a_word_after_five_repeats_unless_the_cap_is_raised(self):
        # FACT: maxDuplicateProblems defaults to 5. A new line could hide behind five old ones.
        with tempfile.TemporaryDirectory() as folder:
            for cap, expected in ((None, 5), (1000, 7)):
                config = Path(folder) / ("cap-%s.json" % cap)
                settings = {"version": "0.2", "language": "en-US", "flagWords": ["color"]}
                if cap:
                    settings["maxDuplicateProblems"] = cap
                config.write_text(json.dumps(settings))
                found = cspell_issues([config], [fixture("duplicates.md")])
                with self.subTest(cap=cap):
                    self.assertEqual(expected, len(found))


class PreferenceForCanadianEnglish(unittest.TestCase):
    """Preference: an American spelling is flagged in prose only, and only by this separate pass."""

    config = CONFIG / "cspell" / "prefer-en-CA.json"

    @classmethod
    def setUpClass(cls):
        cls.issues = cspell_issues([cls.config], [fixture(name) for name in PROSE + ("duplicates.md", "code-and-identifiers.md", "product-names.md")])

    def flagged(self, name):
        return sorted((i["row"], i["text"]) for i in self.issues if i["file"] == str(fixture(name)) and i["flagged"])

    def test_american_prose_is_flagged_word_by_word(self):
        self.assertEqual(PREFERRED_AGAINST_IN_US_PROSE, words(self.issues, fixture("prose-en-US.md"), flagged=True))

    def test_canadian_prose_and_misspellings_give_no_preference_findings(self):
        self.assertEqual([], self.flagged("prose-en-CA.md"))
        self.assertEqual([], self.flagged("prose-misspelled.md"))

    def test_code_fences_inline_code_quotations_and_identifiers_are_exempt(self):
        # Only the prose sentence on row 3 is flagged. The css and tilde fences, `color`,
        # getColor(), ColorBrewer, initialize(), background_color and the quotation are not.
        self.assertEqual([(3, "color")], self.flagged("code-and-identifiers.md"))

    def test_a_repeated_word_is_reported_every_time(self):
        self.assertEqual([(row, "color") for row in range(3, 10)], self.flagged("duplicates.md"))

    def test_a_product_name_is_flagged_until_the_project_exempts_it(self):
        self.assertEqual([(3, "Color")], self.flagged("product-names.md"))
        exempted = cspell_issues([self.config, SPELLING / "product-names.cspell.json"], [fixture("product-names.md")])
        self.assertEqual([], [i for i in exempted if i["flagged"]])


if __name__ == "__main__":
    unittest.main()
