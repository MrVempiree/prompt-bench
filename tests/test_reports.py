"""Tests for report rendering and the CLI entry points."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from prompt_bench.cases import Case, Suite
from prompt_bench.cli import main
from prompt_bench.providers import MockProvider
from prompt_bench.reports import render_json, render_markdown, render_table
from prompt_bench.runner import run_suite


def _run():
    suite = Suite(provider="mock", cases=[
        Case(id="good", prompt="hi", mock_response="hello world",
             scorers=[{"type": "contains", "value": "hello"}]),
        Case(id="bad", prompt="hi", mock_response="hello world",
             scorers=[{"type": "contains", "value": "bye"}]),
    ])
    return run_suite(suite, MockProvider())


class TestReports(unittest.TestCase):
    def test_table_shows_counts_and_cases(self):
        text = render_table(_run())
        self.assertIn("1/2 passed", text)
        self.assertIn("good", text)
        self.assertIn("bad", text)
        self.assertIn("PASS", text)
        self.assertIn("FAIL", text)

    def test_table_with_diff_shows_regression(self):
        diff = [{"id": "bad", "status": "regression", "was_passed": True,
                 "passed": False, "was_score": 1.0, "score": 0.0}]
        self.assertIn("regression", render_table(_run(), diff))

    def test_json_is_parseable_and_complete(self):
        payload = json.loads(render_json(_run()))
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["passed"], 1)
        self.assertAlmostEqual(payload["pass_rate"], 0.5)
        self.assertEqual(len(payload["results"]), 2)
        self.assertEqual(payload["results"][0]["id"], "good")

    def test_json_includes_diff_when_given(self):
        diff = [{"id": "good", "status": "pass"}]
        payload = json.loads(render_json(_run(), diff))
        self.assertEqual(payload["baseline_diff"], diff)

    def test_markdown_has_table_and_summary(self):
        text = render_markdown(_run())
        self.assertIn("# prompt-bench report", text)
        self.assertIn("1/2 passed", text)
        self.assertIn("| `good` |", text)
        self.assertIn("✅ pass", text)
        self.assertIn("❌ fail", text)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cases = Path(self.tmp.name) / "cases.yaml"
        self.cases.write_text(
            "provider: mock\n"
            "cases:\n"
            "  - id: hello\n"
            '    prompt: "Say hi."\n'
            '    mock_response: "hi there"\n'
            "    scorers:\n"
            "      - type: contains\n"
            '        value: "hi"\n',
            encoding="utf-8",
        )

    def test_run_exits_zero_on_all_pass(self):
        self.assertEqual(main(["run", str(self.cases)]), 0)

    def test_run_json_output_file(self):
        out = Path(self.tmp.name) / "report.json"
        code = main(["run", str(self.cases), "--format", "json", "--output", str(out)])
        self.assertEqual(code, 0)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["passed"], 1)

    def test_run_markdown_output_file(self):
        out = Path(self.tmp.name) / "report.md"
        code = main(["run", str(self.cases), "--format", "markdown", "--output", str(out)])
        self.assertEqual(code, 0)
        self.assertIn("prompt-bench report", out.read_text(encoding="utf-8"))

    def test_run_failing_case_exits_one(self):
        self.cases.write_text(
            "provider: mock\n"
            "cases:\n"
            "  - id: hello\n"
            '    prompt: "Say hi."\n'
            '    mock_response: "hi there"\n'
            "    scorers:\n"
            "      - type: contains\n"
            '        value: "zzz"\n',
            encoding="utf-8",
        )
        self.assertEqual(main(["run", str(self.cases)]), 1)

    def test_run_missing_file_exits_two(self):
        self.assertEqual(main(["run", str(Path(self.tmp.name) / "nope.yaml")]), 2)

    def test_baseline_save_then_regression_exit_code(self):
        baseline = Path(self.tmp.name) / "baseline.json"
        self.assertEqual(
            main(["run", str(self.cases), "--baseline", str(baseline), "--save-baseline"]), 0)
        # Change the mock response so the case now fails.
        self.cases.write_text(
            "provider: mock\n"
            "cases:\n"
            "  - id: hello\n"
            '    prompt: "Say hi."\n'
            '    mock_response: "goodbye world"\n'
            "    scorers:\n"
            "      - type: contains\n"
            '        value: "hi"\n',
            encoding="utf-8",
        )
        self.assertEqual(main(["run", str(self.cases), "--baseline", str(baseline)]), 1)

    def test_list_scorers(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["list-scorers"])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        for name in ("exact", "contains", "regex", "json_valid", "length",
                     "forbidden", "keyword_coverage"):
            self.assertIn(name, output)


if __name__ == "__main__":
    unittest.main()
