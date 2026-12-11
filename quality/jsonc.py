# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read JSON with comments and trailing commas, the form CSpell and markdownlint accept.

The standard library has no such reader, and the shared configuration files carry their
licence and provenance as comments. Strings are left alone, so a URL such as
"https://example.org" is not mistaken for a comment.
"""
import json


def _scan(text):
    """Yield (char, in_string) pairs with comments removed."""
    i, n = 0, len(text)
    in_string = False
    while i < n:
        char = text[i]
        if in_string:
            yield char, True
            if char == "\\" and i + 1 < n:
                i += 1
                yield text[i], True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            yield char, True
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                raise ValueError("unterminated /* comment")
            i = end + 2
            continue
        else:
            yield char, False
        i += 1


def loads(text):
    """Parse JSON that may hold // and /* */ comments and trailing commas."""
    stripped = list(_scan(text))
    kept = []
    for index, (char, in_string) in enumerate(stripped):
        if char == "," and not in_string:
            following = next((c for c, s in stripped[index + 1:] if s or not c.isspace()), "")
            if following in ("}", "]"):
                continue
        kept.append(char)
    return json.loads("".join(kept))


def load(path):
    with open(str(path), encoding="utf-8") as handle:
        return loads(handle.read())
