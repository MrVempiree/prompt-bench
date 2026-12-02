"""A minimal YAML-subset parser (stdlib only).

Supports the structures prompt-bench case files need:
- mappings (``key: value``) nested by indentation
- sequences (``- item``), including sequences of mappings
- plain, single-quoted and double-quoted scalars
- block scalars (``|`` literal, ``>`` folded) and ``|-`` / ``>-``
- flow lists (``[a, b]``) and flow maps (``{k: v}``)
- ints, floats, booleans, null; ``#`` comments; ``---`` document marker

This is intentionally NOT a full YAML implementation. Anything outside the
subset above raises :class:`YamlLiteError` with a line number.
"""

from __future__ import annotations

import re


class YamlLiteError(ValueError):
    """Raised when the input is outside the supported YAML subset."""


def _strip_comment(line: str) -> str:
    """Remove a ``#`` comment that is not inside quotes."""
    in_single = in_double = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            # A '#' starts a comment only after whitespace (or at line start).
            if i == 0 or line[i - 1] in " \t":
                return line[:i].rstrip()
    return line.rstrip()


# Escapes a double-quoted YAML scalar may carry (YAML spec section 5.7).
_DOUBLE_QUOTE_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "n": "\n",
    "v": "\v", "f": "\f", "r": "\r", "e": "\x1b",
    '"': '"', "\\": "\\", "/": "/",
    "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}

_ESCAPE_RE = re.compile(
    r"\\(?:(?P<simple>[0abtnvfre\"\\/N_LP])"
    r"|x(?P<hex2>[0-9A-Fa-f]{2})"
    r"|u(?P<hex4>[0-9A-Fa-f]{4})"
    r"|U(?P<hex8>[0-9A-Fa-f]{8}))"
)


def _unescape_double_quoted(text: str) -> str:
    """Expand backslash escapes in a double-quoted scalar.

    The old implementation round-tripped through ``unicode_escape``,
    which mangled every non-ASCII character (``"café"`` became
    ``"cafÃ©"``). Only recognised escapes are expanded; anything else
    (including a stray backslash) is left untouched, and non-ASCII
    characters pass through unchanged.
    """

    def _replace(match: re.Match) -> str:
        if match.group("simple") is not None:
            return _DOUBLE_QUOTE_ESCAPES[match.group("simple")]
        for group in ("hex2", "hex4", "hex8"):
            if match.group(group) is not None:
                return chr(int(match.group(group), 16))
        return match.group(0)

    return _ESCAPE_RE.sub(_replace, text)


def _parse_scalar(text: str):
    text = text.strip()
    if text == "" or text in ("~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in _split_flow(inner)]
    if text.startswith("{") and text.endswith("}"):
        inner = text[1:-1].strip()
        if not inner:
            return {}
        result = {}
        for part in _split_flow(inner):
            key, _, value = part.partition(":")
            result[_parse_scalar(key)] = _parse_scalar(value)
        return result
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return _unescape_double_quoted(text[1:-1])
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _split_flow(text: str):
    """Split a flow collection on top-level commas."""
    parts, depth, buf = [], 0, ""
    in_single = in_double = False
    for ch in text:
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append(buf.strip())
                buf = ""
                continue
        buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _split_key_value(text: str):
    """Split ``key: value`` at the first top-level ``: `` / trailing ``:``."""
    in_single = in_double = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if i == len(text) - 1 or text[i + 1] == " ":
                return text[:i].strip(), text[i + 1 :].strip()
    return None, None


class _Parser:
    def __init__(self, text: str):
        self.lines = []
        for raw in text.splitlines():
            if raw.strip() in ("", "---", "..."):
                continue
            cleaned = _strip_comment(raw)
            if cleaned.strip():
                self.lines.append(cleaned)
        self.pos = 0

    def parse(self):
        if not self.lines:
            return None
        value = self._parse_block(_indent_of(self.lines[0]))
        if self.pos != len(self.lines):
            raise YamlLiteError(f"Unexpected content at line {self.pos + 1}")
        return value

    def _parse_block(self, indent: int):
        if self.pos >= len(self.lines):
            return None
        line = self.lines[self.pos]
        if _indent_of(line) != indent:
            raise YamlLiteError(
                f"Bad indentation at line {self.pos + 1}: {line!r}"
            )
        if line.lstrip().startswith("- ") or line.lstrip() == "-":
            return self._parse_sequence(indent)
        return self._parse_mapping(indent)

    def _parse_sequence(self, indent: int):
        items = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if _indent_of(line) != indent or not (
                line.lstrip().startswith("- ") or line.lstrip() == "-"
            ):
                break
            stripped = line.lstrip()
            content = stripped[1:].lstrip()
            content_indent = indent + (len(stripped) - len(content))
            if not content:
                self.pos += 1
                if self.pos < len(self.lines) and _indent_of(self.lines[self.pos]) > indent:
                    items.append(self._parse_block(_indent_of(self.lines[self.pos])))
                else:
                    items.append(None)
                continue
            key, value = _split_key_value(content)
            if key is not None:
                # Inline mapping start: "- key: value" — rewrite as a mapping
                # block at content_indent and parse it.
                self.lines[self.pos] = " " * content_indent + content
                items.append(self._parse_mapping(content_indent))
            else:
                items.append(_parse_scalar(content))
                self.pos += 1
        return items

    def _parse_mapping(self, indent: int):
        mapping = {}
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if _indent_of(line) != indent or line.lstrip().startswith("- "):
                break
            key, value = _split_key_value(line.strip())
            if key is None:
                raise YamlLiteError(f"Expected 'key: value' at line {self.pos + 1}: {line!r}")
            key = _parse_scalar(key)
            self.pos += 1
            if value in ("|", "|-", ">", ">-"):
                mapping[key] = self._parse_block_scalar(indent, value)
            elif value == "":
                if self.pos < len(self.lines) and _indent_of(self.lines[self.pos]) > indent:
                    mapping[key] = self._parse_block(_indent_of(self.lines[self.pos]))
                else:
                    mapping[key] = None
            else:
                mapping[key] = _parse_scalar(value)
        return mapping

    def _parse_block_scalar(self, parent_indent: int, header: str) -> str:
        folded = header.startswith(">")
        keep_trailing = header.endswith("-")
        collected = []
        block_indent = None
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if line.strip() == "":
                collected.append("")
                self.pos += 1
                continue
            if _indent_of(line) <= parent_indent:
                break
            if block_indent is None:
                block_indent = _indent_of(line)
            collected.append(line[block_indent:])
            self.pos += 1
        while collected and collected[-1] == "":
            collected.pop()
        if folded:
            text = " ".join(part for part in collected if part != "")
        else:
            text = "\n".join(collected)
        return text if keep_trailing else text + "\n"


def loads(text: str):
    """Parse a YAML-subset document into Python objects."""
    return _Parser(text).parse()
