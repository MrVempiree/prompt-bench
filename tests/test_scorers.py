"""Tests for every scorer: pass and fail cases, plus config validation."""

import unittest

from prompt_bench.scorers import (
    DESCRIPTIONS,
    SCORERS,
    run_scorer,
    score_contains,
    score_exact,
    score_forbidden,
    score_json_valid,
    score_keyword_coverage,
    score_length,
    score_regex,
)


class TestExact(unittest.TestCase):
    def test_pass(self):
        result = score_exact("  hello  ", {"expected": "hello"})
        self.assertTrue(result.passed)
        self.assertEqual(result.score, 1.0)

    def test_fail(self):
        result = score_exact("hello world", {"expected": "hello"})
        self.assertFalse(result.passed)
        self.assertEqual(result.score, 0.0)

    def test_case_insensitive(self):
        result = score_exact("Hello", {"expected": "hello", "case_sensitive": False})
        self.assertTrue(result.passed)

    def test_case_sensitive_default(self):
        result = score_exact("Hello", {"expected": "hello"})
        self.assertFalse(result.passed)

    def test_missing_config(self):
        with self.assertRaises(ValueError):
            score_exact("hello", {})


class TestContains(unittest.TestCase):
    def test_pass(self):
        self.assertTrue(score_contains("Hello, Ada!", {"value": "Ada"}).passed)

    def test_fail(self):
        self.assertFalse(score_contains("Hello!", {"value": "Ada"}).passed)

    def test_case_insensitive(self):
        result = score_contains("HELLO ada", {"value": "Ada", "case_sensitive": False})
        self.assertTrue(result.passed)

    def test_missing_config(self):
        with self.assertRaises(ValueError):
            score_contains("hello", {})


class TestRegex(unittest.TestCase):
    def test_pass(self):
        self.assertTrue(score_regex("order 42 confirmed", {"pattern": r"\d+"}).passed)

    def test_fail(self):
        self.assertFalse(score_regex("no digits here", {"pattern": r"^\d+$"}).passed)

    def test_invalid_pattern(self):
        with self.assertRaises(ValueError):
            score_regex("x", {"pattern": "([unclosed"})

    def test_catastrophic_pattern_times_out_instead_of_hanging(self):
        # (a+)+$ on 25 a's + 'b' backtracks exponentially -- without a
        # timeout this hangs the whole run (ReDoS via a case file).
        import time

        start = time.monotonic()
        result = score_regex("a" * 25 + "b", {"pattern": r"(a+)+$", "timeout": 0.1})
        elapsed = time.monotonic() - start
        self.assertFalse(result.passed)
        self.assertIn("timed out", result.detail)
        self.assertLess(elapsed, 5)

    def test_bad_timeout_rejected(self):
        with self.assertRaises(ValueError):
            score_regex("x", {"pattern": r"x", "timeout": 0})
        with self.assertRaises(ValueError):
            score_regex("x", {"pattern": r"x", "timeout": -1})
        with self.assertRaises(ValueError):
            score_regex("x", {"pattern": r"x", "timeout": "fast"})


class TestJsonValid(unittest.TestCase):
    def test_pass(self):
        self.assertTrue(score_json_valid('{"a": 1}', {}).passed)

    def test_pass_with_surrounding_whitespace(self):
        self.assertTrue(score_json_valid('\n  [1, 2, 3]  \n', {}).passed)

    def test_fail(self):
        result = score_json_valid("{not json", {})
        self.assertFalse(result.passed)
        self.assertIn("invalid JSON", result.detail)


class TestLength(unittest.TestCase):
    def test_pass_within_bounds(self):
        self.assertTrue(score_length("hello", {"min": 3, "max": 10}).passed)

    def test_fail_too_short(self):
        self.assertFalse(score_length("hi", {"min": 3}).passed)

    def test_fail_too_long(self):
        self.assertFalse(score_length("this is too long", {"max": 5}).passed)

    def test_only_min_bound(self):
        self.assertTrue(score_length("long enough", {"min": 5}).passed)

    def test_needs_a_bound(self):
        with self.assertRaises(ValueError):
            score_length("hello", {})

    def test_string_min_rejected(self):
        # A quoted "5" in a case file used to raise TypeError mid-run.
        with self.assertRaises(ValueError):
            score_length("hello", {"min": "5"})

    def test_string_max_rejected(self):
        with self.assertRaises(ValueError):
            score_length("hello", {"max": "5"})

    def test_bool_bound_rejected(self):
        # `min: true` silently compared against 1 (bool is an int).
        with self.assertRaises(ValueError):
            score_length("hello", {"min": True})


class TestForbidden(unittest.TestCase):
    def test_pass(self):
        self.assertTrue(
            score_forbidden("A clean answer.", {"phrases": ["As an AI", "sorry"]}).passed
        )

    def test_fail(self):
        result = score_forbidden(
            "As an AI, I cannot help.", {"phrases": ["As an AI", "sorry"]}
        )
        self.assertFalse(result.passed)
        self.assertIn("As an AI", result.detail)

    def test_case_insensitive(self):
        result = score_forbidden(
            "as an ai, no.", {"phrases": ["As an AI"], "case_sensitive": False}
        )
        self.assertFalse(result.passed)

    def test_empty_phrases_rejected(self):
        with self.assertRaises(ValueError):
            score_forbidden("x", {"phrases": []})


class TestKeywordCoverage(unittest.TestCase):
    def test_full_coverage(self):
        result = score_keyword_coverage(
            "Python is fast and secure", {"keywords": ["Python", "fast", "secure"]}
        )
        self.assertTrue(result.passed)
        self.assertEqual(result.score, 1.0)

    def test_partial_coverage_fails_at_default_threshold(self):
        result = score_keyword_coverage(
            "Python is fast", {"keywords": ["Python", "fast", "secure"]}
        )
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.score, 2 / 3)

    def test_partial_coverage_passes_with_lower_threshold(self):
        result = score_keyword_coverage(
            "Python is fast",
            {"keywords": ["Python", "fast", "secure"], "threshold": 0.5},
        )
        self.assertTrue(result.passed)

    def test_invalid_threshold(self):
        with self.assertRaises(ValueError):
            score_keyword_coverage("x", {"keywords": ["x"], "threshold": 1.5})

    def test_empty_keywords_rejected(self):
        with self.assertRaises(ValueError):
            score_keyword_coverage("x", {"keywords": []})


class TestRegistry(unittest.TestCase):
    def test_all_seven_scorers_registered(self):
        self.assertEqual(
            sorted(SCORERS),
            ["contains", "exact", "forbidden", "json_valid",
             "keyword_coverage", "length", "regex"],
        )

    def test_every_scorer_has_a_description(self):
        self.assertEqual(set(DESCRIPTIONS), set(SCORERS))

    def test_unknown_scorer_raises(self):
        with self.assertRaises(ValueError):
            run_scorer("nope", "output", {})


if __name__ == "__main__":
    unittest.main()
