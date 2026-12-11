# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 2.3: shared word lists are modular, tidy, honest about provenance, and off by default."""
import json
import tempfile
import unittest
from pathlib import Path

from quality import jsonc
from quality.tests.support import CONFIG, FIXTURES, ROOT, cspell_issues, node_module_file, words

LISTS_DIR = ROOT / "quality" / "dictionaries"
MISSPELLINGS = ("dict-en.json", "dict-en-us.json", "dict-en-gb.json")


def entries(path):
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def common_misspellings():
    """Lowercase misspellings named in the dictionaries cspell bundles (the part before '->')."""
    found = set()
    for name in MISSPELLINGS:
        path = node_module_file("@cspell/dict-en-common-misspellings/dict/" + name)
        for definition in json.loads(path.read_text(encoding="utf-8")).get("dictionaryDefinitions", []):
            for key in ("flagWords", "suggestWords"):
                found.update(item.split("->")[0].lower() for item in definition.get(key, []))
    return found


class WordListHygiene(unittest.TestCase):
    def lists(self):
        found = sorted(LISTS_DIR.glob("*.txt"))
        self.assertTrue(found, "no word lists in %s" % LISTS_DIR)
        return found

    def test_each_list_names_its_licence_and_provenance(self):
        for path in self.lists():
            with self.subTest(list=path.name):
                head = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")]
                self.assertIn("# SPDX-License-Identifier: CC0-1.0", head)
                self.assertTrue(any(line.startswith("# Provenance: ") and len(line) > 40 for line in head), head)

    def test_entries_are_single_lowercase_words_sorted_and_unique(self):
        for path in self.lists():
            with self.subTest(list=path.name):
                words_in_list = entries(path)
                self.assertTrue(words_in_list, "an empty list adds nothing")
                for word in words_in_list:
                    self.assertEqual(word, word.lower())
                    self.assertNotIn(" ", word)
                self.assertEqual(sorted(words_in_list), words_in_list, "not sorted")
                self.assertEqual(len(set(words_in_list)), len(words_in_list), "duplicate entry")

    def test_no_entry_is_a_common_misspelling(self):
        # Adding a misspelling to a shared list to make a check pass would hide a real error.
        known_wrong = common_misspellings()
        self.assertGreater(len(known_wrong), 1000, "the misspellings data did not load")
        for path in self.lists():
            with self.subTest(list=path.name):
                self.assertEqual(set(), set(entries(path)) & known_wrong)

    def test_every_list_has_a_definition_and_every_definition_a_list(self):
        definitions = jsonc.load(CONFIG / "cspell" / "base.json")["dictionaryDefinitions"]
        defined = {(CONFIG / "cspell" / d["path"]).resolve() for d in definitions}
        self.assertEqual({p.resolve() for p in self.lists()}, defined)
        self.assertEqual(len(definitions), len({d["name"] for d in definitions}), "duplicate dictionary name")

    def test_no_list_is_switched_on_by_the_shared_configuration(self):
        for name in ("base", "en-US", "en-GB", "en-CA"):
            with self.subTest(config=name):
                self.assertEqual([], jsonc.load(CONFIG / "cspell" / (name + ".json")).get("dictionaries", []))


class PreferenceListHygiene(unittest.TestCase):
    """The en-CA preference list only names spellings that a dictionary accepts and a person might use."""

    config = CONFIG / "cspell" / "prefer-en-CA.json"

    def flag_words(self):
        return jsonc.load(self.config)["flagWords"]

    def test_entries_are_lowercase_sorted_and_unique(self):
        listed = self.flag_words()
        self.assertTrue(listed)
        self.assertEqual(sorted(listed), listed, "not sorted")
        self.assertEqual(len(set(listed)), len(listed), "duplicate entry")
        self.assertEqual([w for w in listed if w != w.lower() or " " in w], [])

    def test_no_entry_is_a_common_misspelling(self):
        self.assertEqual(set(), set(self.flag_words()) & common_misspellings())

    def test_every_entry_is_accepted_by_en_us_and_en_ca(self):
        # If either dictionary rejected an entry, the validity pass would already catch it,
        # and the preference list would be redundant or the entry mistaken.
        with tempfile.TemporaryDirectory() as folder:
            text = Path(folder) / "entries.md"
            text.write_text("\n".join("%s" % word for word in self.flag_words()) + "\n")
            for locale in ("en-US", "en-CA"):
                with self.subTest(locale=locale):
                    found = cspell_issues([CONFIG / "cspell" / (locale + ".json")], [text], cwd=folder)
                    self.assertEqual([], sorted({i["text"] for i in found}))


class ListsAreSelectable(unittest.TestCase):
    """One fixture word per list is flagged with its list off and accepted with it on.

    Checked under en-CA because that is where the words were found unknown. FACT: en-US
    already knows alfa and llms, so those two entries only matter to en-CA repositories.
    """

    FIXTURE = (FIXTURES / "spelling" / "technical-terms.md").relative_to(ROOT)
    BY_LIST = {
        "accessibility": {"alfa", "wcag"},
        "ai-ml": {"ollama", "llms"},
        "government": {"uswds"},
        "open-source": {"shellcheck"},
    }

    def unknown(self, selected):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "select.json"
            config.write_text(json.dumps({
                "version": "0.2",
                "import": [str(CONFIG / "cspell" / "en-CA.json")],
                "dictionaries": ["baseline-" + name for name in selected],
            }))
            return words(cspell_issues([config], [self.FIXTURE]), self.FIXTURE)

    def test_without_any_list_every_technical_word_is_unknown(self):
        everything = set().union(*self.BY_LIST.values())
        self.assertEqual(everything, self.unknown([]))

    def test_each_list_accepts_its_own_words_and_nothing_else(self):
        everything = set().union(*self.BY_LIST.values())
        for name, own in self.BY_LIST.items():
            with self.subTest(list=name):
                self.assertEqual(everything - own, self.unknown([name]))

    def test_all_lists_together_accept_everything(self):
        self.assertEqual(set(), self.unknown(sorted(self.BY_LIST)))


if __name__ == "__main__":
    unittest.main()
