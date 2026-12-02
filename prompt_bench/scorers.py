"""Scorers: pure functions that grade one model output.

Every scorer takes ``(output: str, config: dict)`` and returns a
:class:`ScoreResult` with ``passed`` (bool), ``score`` (0.0–1.0) and a human
readable ``detail``. Scorer configs are validated up front; a bad config
raises :class:`ValueError` instead of silently passing.
"""

from __future__ import annotations

import json
import re
import signal
import threading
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


class _RegexTimeout(Exception):
    """Raised by the SIGALRM handler when a regex search runs too long."""


# Sentinel returned by _timed_search when the pattern times out.
_TIMED_OUT = object()


def _timed_search(compiled, output: str, timeout: float):
    """Run ``compiled.search(output)`` bounded by *timeout* seconds.

    Python's ``re`` has no timeout, and a catastrophic pattern (e.g.
    ``(a+)+$`` on a long string) can hang the whole run -- a ReDoS via a
    case file. A worker thread cannot bound it: the regex engine holds
    the GIL without yielding, so ``Thread.join(timeout)`` blocks until
    the match finishes (verified: ``join(0.1)`` took the full ~5 s).
    Instead, on Unix in the main thread, a ``SIGALRM`` timer interrupts
    the match -- the ``re`` engine checks signals periodically, so the
    alarm fires inside the search (verified: interrupted at ~0.1 s).
    Where signals are unavailable (a non-main thread, or Windows, which
    has no ``setitimer``), the search runs unguarded; the previous
    handler and timer are restored afterwards either way.
    """
    if (threading.current_thread() is threading.main_thread()
            and hasattr(signal, "setitimer")):
        def _handler(signum, frame):
            raise _RegexTimeout()

        old_handler = signal.signal(signal.SIGALRM, _handler)
        old_timer = signal.getitimer(signal.ITIMER_REAL)
        try:
            signal.setitimer(signal.ITIMER_REAL, timeout)
            return compiled.search(output)
        except _RegexTimeout:
            return _TIMED_OUT
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old_handler)
            if old_timer[0] > 0:
                signal.setitimer(signal.ITIMER_REAL, old_timer[0], old_timer[1])
    return compiled.search(output)


def score_regex(output: str, config: dict) -> ScoreResult:
    """Passes when ``pattern`` (a regular expression) matches the output.

    ``timeout`` (seconds, default 2) bounds the match: a pattern that
    does not finish in time fails the case with a timeout detail instead
    of hanging the run (see ``_timed_search``). The bound uses SIGALRM,
    so it only applies on Unix in the main thread; elsewhere the search
    runs unguarded.
    """
    _require(config, "pattern")
    pattern = str(config["pattern"])
    timeout = config.get("timeout", 2)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("regex scorer 'timeout' must be a positive number of seconds")
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex pattern {pattern!r}: {exc}") from exc
    match = _timed_search(compiled, output, timeout)
    if match is _TIMED_OUT:
        return ScoreResult(
            "regex", False, 0.0,
            f"pattern {pattern!r} timed out after {timeout}s (possible ReDoS)",
        )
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
    for name, bound in (("min", minimum), ("max", maximum)):
        if bound is not None and (
            isinstance(bound, bool) or not isinstance(bound, (int, float))
        ):
            # A quoted "5" in a case file, or a stray `true`, used to
            # raise TypeError mid-run (or, for a bool, silently compare
            # against 1). Reject it up front as a config error instead.
            raise ValueError(
                f"length scorer '{name}' must be a number, got {bound!r}"
            )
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
