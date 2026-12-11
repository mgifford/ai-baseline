# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The JSON-with-comments reader keeps strings intact and drops only comments and trailing commas."""
import unittest

from quality import jsonc


class Jsonc(unittest.TestCase):
    def test_plain_json_is_unchanged(self):
        self.assertEqual({"a": [1, 2], "b": "x"}, jsonc.loads('{"a": [1, 2], "b": "x"}'))

    def test_line_and_block_comments_are_removed(self):
        text = '// SPDX line\n{\n  "a": 1, // trailing\n  /* block\n  comment */ "b": 2\n}\n'
        self.assertEqual({"a": 1, "b": 2}, jsonc.loads(text))

    def test_comment_markers_inside_strings_are_kept(self):
        self.assertEqual({"url": "https://example.org/a//b", "c": "/* not a comment */"},
                         jsonc.loads('{"url": "https://example.org/a//b", "c": "/* not a comment */"}'))

    def test_escaped_quote_does_not_end_a_string(self):
        self.assertEqual({"a": 'say "//hi"'}, jsonc.loads('{"a": "say \\"//hi\\""}'))

    def test_trailing_commas_are_removed_but_commas_in_strings_are_kept(self):
        self.assertEqual({"a": [1, 2], "b": "x,}"}, jsonc.loads('{"a": [1, 2,], "b": "x,}",}'))

    def test_trailing_comma_before_a_comment_and_a_closing_bracket(self):
        self.assertEqual({"a": [1]}, jsonc.loads('{"a": [1, // last\n]}'))

    def test_an_unterminated_block_comment_is_an_error(self):
        with self.assertRaises(ValueError):
            jsonc.loads('{"a": 1} /* open')

    def test_invalid_json_still_raises(self):
        with self.assertRaises(ValueError):
            jsonc.loads('{"a": }')


if __name__ == "__main__":
    unittest.main()
