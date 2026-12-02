"""Tests for the mock provider, the runner, and baseline diffing."""

import json
import tempfile
import unittest
from pathlib import Path

from prompt_bench.cases import Case, Suite
from prompt_bench.providers import MockProvider, OpenAICompatibleProvider, ProviderError, build_provider
from prompt_bench.runner import (
    diff_baseline,
    has_regression,
    load_baseline,
    run_suite,
    save_baseline,
)


class _FailingProvider:
    def generate(self, prompt, case):
        raise ProviderError("boom")


class TestMockProvider(unittest.TestCase):
    def test_returns_mock_response(self):
        provider = MockProvider()
        self.assertEqual(
            provider.generate("anything", {"mock_response": "canned"}), "canned"
        )

    def test_default_reply_is_deterministic(self):
        provider = MockProvider()
        first = provider.generate("Say hi.", {})
        second = provider.generate("Say hi.", {})
        self.assertEqual(first, second)
        self.assertIn("Say hi.", first)

    def test_build_provider_mock(self):
        self.assertIsInstance(build_provider("mock"), MockProvider)

    def test_build_provider_unknown(self):
        with self.assertRaises(ProviderError):
            build_provider("nope")

    def test_openai_provider_needs_key(self):
        with self.assertRaises(ProviderError):
            OpenAICompatibleProvider(api_key=None)


class TestRunner(unittest.TestCase):
    def _suite(self, cases):
        return Suite(provider="mock", cases=cases)

    def test_all_pass(self):
        suite = self._suite([
            Case(id="a", prompt="hi", mock_response="hello",
                 scorers=[{"type": "contains", "value": "hello"}]),
            Case(id="b", prompt="num", mock_response="42",
                 scorers=[{"type": "exact", "expected": "42"}]),
        ])
        run = run_suite(suite, MockProvider())
        self.assertEqual(run.total, 2)
        self.assertEqual(run.passed_count, 2)
        self.assertEqual(run.pass_rate, 1.0)
        self.assertTrue(run.all_passed)

    def test_partial_pass_and_score(self):
        suite = self._suite([
            Case(id="a", prompt="hi", mock_response="hello",
                 scorers=[{"type": "contains", "value": "hello"}]),
            Case(id="b", prompt="hi", mock_response="hello",
                 scorers=[{"type": "contains", "value": "bye"}]),
        ])
        run = run_suite(suite, MockProvider())
        self.assertEqual(run.passed_count, 1)
        self.assertEqual(run.pass_rate, 0.5)
        self.assertFalse(run.all_passed)

    def test_partial_scorer_credit(self):
        suite = self._suite([
            Case(id="a", prompt="hi", mock_response="Python is fast",
                 scorers=[{"type": "keyword_coverage",
                           "keywords": ["Python", "fast", "secure"]}]),
        ])
        run = run_suite(suite, MockProvider())
        self.assertAlmostEqual(run.results[0].score, 2 / 3)
        self.assertFalse(run.results[0].passed)

    def test_provider_failure_marks_case_failed(self):
        suite = self._suite([
            Case(id="a", prompt="hi", scorers=[{"type": "contains", "value": "x"}]),
        ])
        run = run_suite(suite, _FailingProvider())
        self.assertFalse(run.results[0].passed)
        self.assertIn("boom", run.results[0].error)

    def test_bad_scorer_config_marks_case_failed(self):
        suite = self._suite([
            Case(id="a", prompt="hi", mock_response="hello",
                 scorers=[{"type": "nope"}]),
        ])
        run = run_suite(suite, MockProvider())
        self.assertFalse(run.results[0].passed)
        self.assertIn("unknown scorer", run.results[0].error)

    def test_provider_returning_none_marks_case_failed_not_crash(self):
        """A provider returning None (e.g. a tool-call-only chat reply
        with a null content field) used to crash the whole run with
        TypeError inside the scorer. The case fails with a clear error
        and the remaining cases still run."""

        class FlakyProvider:
            def __init__(self):
                self.calls = 0

            def generate(self, prompt, case):
                self.calls += 1
                return None if self.calls == 1 else "hello world"

        suite = self._suite([
            Case(id="a", prompt="hi",
                 scorers=[{"type": "contains", "value": "x"}]),
            Case(id="b", prompt="hi",
                 scorers=[{"type": "contains", "value": "world"}]),
        ])
        run = run_suite(suite, FlakyProvider())
        self.assertEqual(run.total, 2)
        self.assertFalse(run.results[0].passed)
        self.assertIn("non-string", run.results[0].error)
        self.assertIn("NoneType", run.results[0].error)
        self.assertTrue(run.results[1].passed)

    def test_provider_returning_dict_is_not_silently_mis_scored(self):
        """A dict output used to be scored by key membership (``in`` on
        a dict tests keys, not text), so a case could fail for the wrong
        reason. It is a case error now."""

        class DictProvider:
            def generate(self, prompt, case):
                return {"text": "hello"}

        suite = self._suite([
            Case(id="a", prompt="hi",
                 scorers=[{"type": "contains", "value": "hello"}]),
        ])
        run = run_suite(suite, DictProvider())
        self.assertFalse(run.results[0].passed)
        self.assertIn("non-string", run.results[0].error)
        self.assertIn("dict", run.results[0].error)

    def test_template_variables_rendered_before_provider(self):
        seen = {}

        class SpyProvider:
            def generate(self, prompt, case):
                seen["prompt"] = prompt
                return "ok"

        suite = self._suite([
            Case(id="a", prompt="Hello {name}", variables={"name": "Ada"},
                 scorers=[{"type": "contains", "value": "ok"}]),
        ])
        run_suite(suite, SpyProvider())
        self.assertEqual(seen["prompt"], "Hello Ada")


class TestBaseline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / "baseline.json")

    def _run(self, passed_map):
        suite = Suite(provider="mock", cases=[
            Case(id=cid, prompt="hi",
                 mock_response="yes" if ok else "no",
                 scorers=[{"type": "contains", "value": "yes"}])
            for cid, ok in passed_map.items()
        ])
        return run_suite(suite, MockProvider())

    def test_save_and_load_roundtrip(self):
        run = self._run({"a": True, "b": False})
        save_baseline(run, self.path)
        baseline = load_baseline(self.path)
        self.assertEqual(baseline, {"a": {"passed": True, "score": 1.0},
                                    "b": {"passed": False, "score": 0.0}})

    def test_diff_detects_regression(self):
        first = self._run({"a": True, "b": True})
        save_baseline(first, self.path)
        second = self._run({"a": False, "b": True})
        diff = diff_baseline(load_baseline(self.path), second)
        by_id = {entry["id"]: entry["status"] for entry in diff}
        self.assertEqual(by_id["a"], "regression")
        self.assertEqual(by_id["b"], "pass")
        self.assertTrue(has_regression(diff))

    def test_diff_detects_improvement_and_new(self):
        first = self._run({"a": False})
        save_baseline(first, self.path)
        second = self._run({"a": True, "b": True})
        diff = diff_baseline(load_baseline(self.path), second)
        by_id = {entry["id"]: entry["status"] for entry in diff}
        self.assertEqual(by_id["a"], "improvement")
        self.assertEqual(by_id["b"], "new")
        self.assertFalse(has_regression(diff))

    def test_diff_detects_missing_case(self):
        first = self._run({"a": True, "gone": True})
        save_baseline(first, self.path)
        second = self._run({"a": True})
        diff = diff_baseline(load_baseline(self.path), second)
        by_id = {entry["id"]: entry["status"] for entry in diff}
        self.assertEqual(by_id["gone"], "missing")

    def test_diff_stable_run_has_no_regression(self):
        first = self._run({"a": True, "b": False})
        save_baseline(first, self.path)
        second = self._run({"a": True, "b": False})
        diff = diff_baseline(load_baseline(self.path), second)
        by_id = {entry["id"]: entry["status"] for entry in diff}
        self.assertEqual(by_id, {"a": "pass", "b": "fail"})
        self.assertFalse(has_regression(diff))

    def test_load_invalid_baseline(self):
        Path(self.path).write_text("{bad json", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_baseline(self.path)

    def test_load_missing_baseline(self):
        with self.assertRaises(ValueError):
            load_baseline(str(Path(self.tmp.name) / "missing.json"))

    def test_diff_tolerates_malformed_baseline_entries(self):
        # A baseline is user-editable JSON; one bad entry must not kill
        # the run. {"x": true} used to raise AttributeError on .get().
        run = self._run({"x": True, "y": True, "z": True})
        diff = diff_baseline({
            "x": True,                                    # not a dict
            "y": {"passed": "yes", "score": 1.0},          # non-bool passed
            "z": {"passed": True, "score": "high"},        # non-numeric score
            "gone": 42,                                    # baseline-only, not a dict
        }, run)
        by_id = {entry["id"]: entry for entry in diff}
        self.assertEqual(by_id["x"]["status"], "new")
        self.assertIsNone(by_id["x"]["was_passed"])
        self.assertIsNone(by_id["x"]["was_score"])
        self.assertEqual(by_id["y"]["status"], "new")
        self.assertIsNone(by_id["y"]["was_passed"])
        self.assertEqual(by_id["z"]["status"], "pass")
        self.assertTrue(by_id["z"]["was_passed"])
        self.assertIsNone(by_id["z"]["was_score"])
        self.assertEqual(by_id["gone"]["status"], "missing")
        self.assertIsNone(by_id["gone"]["was_passed"])
        self.assertIsNone(by_id["gone"]["was_score"])
        self.assertFalse(has_regression(diff))


if __name__ == "__main__":
    unittest.main()
