# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader for the block-style YAML this repository's workflow files are written in. Tests only.

The Python standard library has no YAML parser, and actionlint (a separate program) checks the
real syntax. This reader exists so the structural tests can walk a workflow without a dependency.
It accepts only: block mappings, block sequences, plain scalars, single- and double-quoted
scalars, literal block scalars (| and |-) and comments. Anything else (flow collections, anchors,
aliases, tags, folded scalars, document markers, tabs in indentation, duplicate keys) raises
YamlError, so a construct it does not understand can never be misread silently.

Every scalar is returned as a string; an empty value is None.
"""
import re

KEY = re.compile(r"^(?P<key>[A-Za-z0-9_.\-/]+|'[^']*'|\"[^\"]*\"):(?:\s+(?P<value>.*)|$)")
REFUSED_START = tuple("{[&*!>%@`")


class YamlError(ValueError):
    pass


def _strip_comment(text):
    """Remove a trailing comment that is outside quotes."""
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"" and (i == 0 or text[i - 1] in " :-"):
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text.rstrip()


def _scalar(text, number):
    text = text.strip()
    if not text:
        return None
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'" or "'" in text[1:-1].replace("''", ""):
            raise YamlError("line %d: unsupported single-quoted scalar" % number)
        return text[1:-1].replace("''", "'")
    if text[0] == '"':
        inner = text[1:-1]
        if len(text) < 2 or text[-1] != '"' or '"' in re.sub(r'\\[\\"]', "", inner) or "\\" in re.sub(r'\\[\\"]', "", inner):
            raise YamlError("line %d: unsupported double-quoted scalar (only \\\" and \\\\ escapes)" % number)
        return re.sub(r'\\([\\"])', r"\1", inner)
    if text.startswith(REFUSED_START) or text.startswith("- ") or text == "-":
        raise YamlError("line %d: unsupported construct %r" % (number, text[:20]))
    if ": " in text or text.endswith(":"):
        raise YamlError("line %d: a plain scalar must not contain ': ' (%r)" % (number, text[:40]))
    return text


class _Reader:
    def __init__(self, text):
        self.lines = text.split("\n")
        self.i = 0
        for number, line in enumerate(self.lines, 1):
            if "\t" in line[:len(line) - len(line.lstrip(" \t"))]:
                raise YamlError("line %d: tab in indentation" % number)
            if line.strip() in ("---", "..."):
                raise YamlError("line %d: document markers are not supported" % number)

    def _next(self):
        """(indent, text without comment, line number) of the next significant line, or None."""
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            text = _strip_comment(raw)
            if text.strip():
                return len(raw) - len(raw.lstrip(" ")), text.strip(), self.i + 1
            self.i += 1
        return None

    def block(self, indent):
        found = self._next()
        if found is None or found[0] < indent:
            return None
        if found[1] == "-" or found[1].startswith("- "):
            return self.sequence(found[0])
        return self.mapping(found[0])

    def literal(self, parent_indent, keep_final_newline):
        collected = []
        self.i += 1
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip() and len(raw) - len(raw.lstrip(" ")) <= parent_indent:
                break
            collected.append(raw)
            self.i += 1
        while collected and not collected[-1].strip():
            collected.pop()
        width = min((len(r) - len(r.lstrip(" ")) for r in collected if r.strip()), default=0)
        body = "\n".join(r[width:] for r in collected)
        return body + ("\n" if keep_final_newline and body else "")

    def value(self, text, indent, number):
        if text in ("|", "|-"):
            return self.literal(indent, text == "|")
        self.i += 1
        if text:
            return _scalar(text, number)
        return self.block(indent + 1)

    def mapping(self, indent, first=None):
        result = {}
        while True:
            found = first or self._next()
            first = None
            if found is None or found[0] < indent:
                return result
            line_indent, text, number = found
            if line_indent > indent:
                raise YamlError("line %d: unexpected indentation" % number)
            if text.startswith("- ") or text == "-":
                return result
            match = KEY.match(text)
            if not match:
                raise YamlError("line %d: expected 'key: value', got %r" % (number, text[:40]))
            key = _scalar(match.group("key"), number)
            if key in result:
                raise YamlError("line %d: duplicate key %r" % (number, key))
            result[key] = self.value((match.group("value") or "").strip(), indent, number)

    def sequence(self, indent):
        result = []
        while True:
            found = self._next()
            if found is None or found[0] != indent or not (found[1] == "-" or found[1].startswith("- ")):
                if found is not None and found[0] > indent:
                    raise YamlError("line %d: unexpected indentation" % found[2])
                return result
            _, text, number = found
            rest = text[1:].strip()
            if not rest:
                self.i += 1
                result.append(self.block(indent + 1))
            elif KEY.match(rest):
                result.append(self.mapping(indent + 2, first=(indent + 2, rest, number)))
            else:
                self.i += 1
                result.append(_scalar(rest, number))


def load(text):
    reader = _Reader(text)
    document = reader.block(0)
    leftover = reader._next()
    if leftover is not None:
        raise YamlError("line %d: could not read from here" % leftover[2])
    return document
