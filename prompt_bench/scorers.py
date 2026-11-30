"""Scorers: pure functions that grade one model output.

Every scorer takes ``(output: str, config: dict)`` and returns a
:class:`ScoreResult` with ``passed`` (bool), ``score`` (0.0–1.0) and a human
readable ``detail``. Scorer configs are validated up front; a bad config
raises :class:`ValueError` instead of silently passing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass
class ScoreResult:
    scorer: str
    passed: bool
    score: float
    detail: str


def _require(config: dict, *keys: str) -> None:
    missing = [k for k in keys if k not in config]
    if missing:
        raise ValueError(f"scorer config missing required key(s): {', '.join(missing)}")


def _casefold(text: str, case_sensitive: bool) -> str:
    return text if case_sensitive else text.casefold()


def score_exact(output: str, config: dict) -> ScoreResult:
    """Passes when the output equals ``expected`` exactly (after stripping)."""
    _require(config, "expected")
    expected = str(config["expected"])
    case_sensitive = bool(config.get("case_sensitive", True))
    got, want = _casefold(output.strip(), case_sensitive), _casefold(expected.strip(), case_sensitive)
    passed = got == want
    return ScoreResult(
        "exact", passed, 1.0 if passed else 0.0,
        "output equals expected" if passed else f"expected {expected!r}, got {output.strip()!r}",
    )


def score_contains(output: str, config: dict) -> ScoreResult:
    """Passes when ``value`` appears anywhere in the output."""
    _require(config, "value")
    value = str(config["value"])
    case_sensitive = bool(config.get("case_sensitive", True))
    haystack, needle = _casefold(output, case_sensitive), _casefold(value, case_sensitive)
    passed = needle in haystack
    return ScoreResult(
        "contains", passed, 1.0 if passed else 0.0,
        f"output contains {value!r}" if passed else f"output does not contain {value!r}",
    )


def score_regex(output: str, config: dict) -> ScoreResult:
    """Passes when ``pattern`` (a regular expression) matches the output."""
    _require(config, "pattern")
    pattern = str(config["pattern"])
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex pattern {pattern!r}: {exc}") from exc
    match = compiled.search(output)
    passed = match is not None
    return ScoreResult(
        "regex", passed, 1.0 if passed else 0.0,
        f"pattern {pattern!r} matched" if passed else f"pattern {pattern!r} did not match",
    )


def score_json_valid(output: str, config: dict) -> ScoreResult:
    """Passes when the output (after stripping) parses as valid JSON."""
    try:
        json.loads(output.strip())
    except (json.JSONDecodeError, ValueError) as exc:
        return ScoreResult("json_valid", False, 0.0, f"invalid JSON: {exc}")
    return ScoreResult("json_valid", True, 1.0, "output is valid JSON")


def score_length(output: str, config: dict) -> ScoreResult:
    """Passes when ``min <= len(output) <= max`` (characters, either bound optional)."""
    if "min" not in config and "max" not in config:
        raise ValueError("length scorer needs at least one of 'min' or 'max'")
    length = len(output)
    minimum = config.get("min")
    maximum = config.get("max")
    if minimum is not None and length < minimum:
        return ScoreResult("length", False, 0.0, f"length {length} is below minimum {minimum}")
    if maximum is not None and length > maximum:
        return ScoreResult("length", False, 0.0, f"length {length} exceeds maximum {maximum}")
    bounds = []
    if minimum is not None:
        bounds.append(f">={minimum}")
    if maximum is not None:
        bounds.append(f"<={maximum}")
    return ScoreResult("length", True, 1.0, f"length {length} within {' and '.join(bounds)}")


def score_forbidden(output: str, config: dict) -> ScoreResult:
    """Passes when NONE of the ``phrases`` appear in the output."""
    _require(config, "phrases")
    phrases = config["phrases"]
    if not isinstance(phrases, (list, tuple)) or not phrases:
        raise ValueError("forbidden scorer needs a non-empty 'phrases' list")
    case_sensitive = bool(config.get("case_sensitive", True))
    haystack = _casefold(output, case_sensitive)
    found = [p for p in phrases if _casefold(str(p), case_sensitive) in haystack]
    if found:
        return ScoreResult("forbidden", False, 0.0, f"forbidden phrase(s) found: {found}")
    return ScoreResult("forbidden", True, 1.0, "no forbidden phrases present")


def score_keyword_coverage(output: str, config: dict) -> ScoreResult:
    """Scores the fraction of ``keywords`` present in the output.

    Passes when the fraction present is >= ``threshold`` (default 1.0, i.e.
    every keyword must appear). The score is the fraction itself, so partial
    coverage still earns partial credit.
    """
    _require(config, "keywords")
    keywords = config["keywords"]
    if not isinstance(keywords, (list, tuple)) or not keywords:
        raise ValueError("keyword_coverage scorer needs a non-empty 'keywords' list")
    threshold = float(config.get("threshold", 1.0))
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("keyword_coverage 'threshold' must be between 0 and 1")
    case_sensitive = bool(config.get("case_sensitive", True))
    haystack = _casefold(output, case_sensitive)
    present = [k for k in keywords if _casefold(str(k), case_sensitive) in haystack]
    fraction = len(present) / len(keywords)
    missing = [k for k in keywords if k not in present]
    return ScoreResult(
        "keyword_coverage", fraction >= threshold, fraction,
        f"{len(present)}/{len(keywords)} keywords present"
        + (f"; missing: {missing}" if missing else ""),
    )


SCORERS = {
    "exact": score_exact,
    "contains": score_contains,
    "regex": score_regex,
    "json_valid": score_json_valid,
    "length": score_length,
    "forbidden": score_forbidden,
    "keyword_coverage": score_keyword_coverage,
}

DESCRIPTIONS = {
    "exact": "Output must equal `expected` exactly (after stripping whitespace).",
    "contains": "Output must contain the substring `value`.",
    "regex": "Output must match the regular expression `pattern`.",
    "json_valid": "Output must parse as valid JSON.",
    "length": "Output length must satisfy `min` and/or `max` (characters).",
    "forbidden": "None of the strings in `phrases` may appear in the output.",
    "keyword_coverage": "At least `threshold` (default 1.0) of `keywords` must appear; score is the fraction present.",
}


def run_scorer(name: str, output: str, config: dict) -> ScoreResult:
    """Run one named scorer; raises ValueError for unknown scorers."""
    try:
        scorer = SCORERS[name]
    except KeyError:
        raise ValueError(
            f"unknown scorer {name!r}; available: {', '.join(sorted(SCORERS))}"
        ) from None
    return scorer(output, config)
