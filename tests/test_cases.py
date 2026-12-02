"""Tests for case-file loading (YAML subset + JSON) and template rendering."""

import json
import tempfile
import unittest
from pathlib import Path

from prompt_bench.cases import Case, CaseError, load_suite


def _write_tmp(tmpdir, name, content):
    path = Path(tmpdir) / name
    path.write_text(content, encoding="utf-8")
    return str(path)


class TestLoadYaml(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_loads_yaml_case_file(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
model: mock-1
cases:
  - id: hello
    prompt: "Say hello to {name}."
    variables:
      name: Ada
    mock_response: "Hello, Ada!"
    scorers:
      - type: contains
        value: "Ada"
""")
        suite = load_suite(path)
        self.assertEqual(suite.provider, "mock")
        self.assertEqual(suite.model, "mock-1")
        self.assertEqual(len(suite.cases), 1)
        self.assertEqual(suite.cases[0].id, "hello")
        self.assertEqual(suite.cases[0].mock_response, "Hello, Ada!")

    def test_block_scalar_prompt(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
cases:
  - id: multi
    prompt: |
      Line one.
      Line two.
    scorers:
      - type: length
        min: 1
""")
        suite = load_suite(path)
        self.assertEqual(suite.cases[0].prompt, "Line one.\nLine two.\n")

    def test_double_quoted_unicode_is_preserved(self):
        # Double-quoted scalars used to round-trip through
        # ``unicode_escape``, mangling every non-ASCII character
        # ("café" became "cafÃ©").
        path = _write_tmp(self.tmp.name, "cases.yaml",
                          'provider: mock\ncases:\n'
                          '  - id: uni\n'
                          '    prompt: "café ☕"\n'
                          '    scorers:\n'
                          '      - type: length\n'
                          '        min: 1\n')
        suite = load_suite(path)
        self.assertEqual(suite.cases[0].prompt, "café ☕")

    def test_double_quoted_escapes_still_expand(self):
        path = _write_tmp(self.tmp.name, "cases.yaml",
                          'provider: mock\ncases:\n'
                          '  - id: esc\n'
                          '    prompt: "tab\\tnl\\nend"\n'
                          '    scorers:\n'
                          '      - type: length\n'
                          '        min: 1\n')
        suite = load_suite(path)
        self.assertEqual(suite.cases[0].prompt, "tab\tnl\nend")

    def test_double_quoted_unicode_escapes(self):
        path = _write_tmp(self.tmp.name, "cases.yaml",
                          'provider: mock\ncases:\n'
                          '  - id: uesc\n'
                          '    prompt: "\\u00e9\\U0001F600"\n'
                          '    scorers:\n'
                          '      - type: length\n'
                          '        min: 1\n')
        suite = load_suite(path)
        self.assertEqual(suite.cases[0].prompt, "é😀")

    def test_flow_list_scorers(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
cases:
  - id: kw
    prompt: "hi"
    scorers:
      - type: keyword_coverage
        keywords: ["a", "b"]
""")
        suite = load_suite(path)
        self.assertEqual(suite.cases[0].scorers[0]["keywords"], ["a", "b"])

    def test_missing_cases_list(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", "provider: mock\n")
        with self.assertRaises(CaseError):
            load_suite(path)

    def test_duplicate_ids_rejected(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
cases:
  - id: dup
    prompt: "one"
    scorers:
      - type: contains
        value: "one"
  - id: dup
    prompt: "two"
    scorers:
      - type: contains
        value: "two"
""")
        with self.assertRaises(CaseError):
            load_suite(path)

    def test_missing_prompt_rejected(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
cases:
  - id: noprompt
    scorers:
      - type: contains
        value: "x"
""")
        with self.assertRaises(CaseError):
            load_suite(path)

    def test_missing_scorers_rejected(self):
        path = _write_tmp(self.tmp.name, "cases.yaml", """
provider: mock
cases:
  - id: noscorers
    prompt: "hi"
""")
        with self.assertRaises(CaseError):
            load_suite(path)

    def test_bad_extension_rejected(self):
        path = _write_tmp(self.tmp.name, "cases.txt", "provider: mock\n")
        with self.assertRaises(CaseError):
            load_suite(path)

    def test_missing_file_rejected(self):
        with self.assertRaises(CaseError):
            load_suite(str(Path(self.tmp.name) / "nope.yaml"))


class TestLoadJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_loads_json_case_file(self):
        data = {"provider": "mock", "cases": [
            {"id": "j1", "prompt": "hi", "scorers": [{"type": "length", "min": 1}]}
        ]}
        path = _write_tmp(self.tmp.name, "cases.json", json.dumps(data))
        suite = load_suite(path)
        self.assertEqual(len(suite.cases), 1)
        self.assertEqual(suite.cases[0].id, "j1")

    def test_invalid_json_rejected(self):
        path = _write_tmp(self.tmp.name, "cases.json", "{not json")
        with self.assertRaises(CaseError):
            load_suite(path)


class TestRenderPrompt(unittest.TestCase):
    def test_substitutes_variables(self):
        case = Case(id="x", prompt="Hello {name}, you are {age}.",
                    variables={"name": "Ada", "age": 36})
        self.assertEqual(case.render_prompt(), "Hello Ada, you are 36.")

    def test_unknown_braces_left_alone(self):
        case = Case(id="x", prompt='Reply with JSON like {"key": "value"}.')
        self.assertEqual(case.render_prompt(), 'Reply with JSON like {"key": "value"}.')


if __name__ == "__main__":
    unittest.main()
