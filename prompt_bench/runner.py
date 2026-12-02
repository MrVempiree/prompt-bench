"""Runner: execute a Suite against a provider and score every case.

Also handles baselines: a baseline file maps case id -> {"passed": bool,
"score": float}. Comparing a run against a baseline classifies each case as
``pass`` / ``fail`` / ``regression`` (passed before, fails now) /
``improvement`` (failed before, passes now) / ``new`` / ``missing``.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .cases import Case, Suite
from .providers import ProviderError
from .scorers import ScoreResult, run_scorer


@dataclass
class CaseResult:
    case_id: str
    prompt: str
    output: str
    passed: bool
    score: float
    scores: list = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.case_id,
            "prompt": self.prompt,
            "output": self.output,
            "passed": self.passed,
            "score": round(self.score, 4),
            "scores": [
                {"scorer": s.scorer, "passed": s.passed, "score": s.score, "detail": s.detail}
                for s in self.scores
            ],
            "error": self.error,
        }


@dataclass
class RunResult:
    results: list
    duration_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed_count(self) -> int:
        return sum(1 for r in self.results if r.passed)

    @property
    def pass_rate(self) -> float:
        return self.passed_count / self.total if self.total else 0.0

    @property
    def all_passed(self) -> bool:
        return self.total > 0 and self.passed_count == self.total

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "passed": self.passed_count,
            "pass_rate": round(self.pass_rate, 4),
            "duration_seconds": round(self.duration_seconds, 3),
            "results": [r.to_dict() for r in self.results],
        }


def run_suite(suite: Suite, provider) -> RunResult:
    """Run every case in ``suite`` through ``provider`` and score the outputs."""
    started = time.monotonic()
    results = []
    for case in suite.cases:
        results.append(_run_case(case, provider))
    return RunResult(results=results, duration_seconds=time.monotonic() - started)


def _run_case(case: Case, provider) -> CaseResult:
    prompt = case.render_prompt()
    try:
        output = provider.generate(prompt, {"id": case.id, "mock_response": case.mock_response})
    except ProviderError as exc:
        return CaseResult(case.id, prompt, "", False, 0.0, [], error=str(exc))
    except Exception as exc:  # provider bugs must not kill the whole run
        return CaseResult(case.id, prompt, "", False, 0.0, [], error=f"provider error: {exc}")

    if not isinstance(output, str):
        # A provider returning None (e.g. a tool-call-only chat reply
        # with a null content field) or a dict used to crash the run
        # with TypeError inside a scorer -- or, for a dict, be silently
        # mis-scored (``in`` on a dict tests keys, not text). The case
        # fails with a clear error and the run continues.
        return CaseResult(
            case.id, prompt, "", False, 0.0, [],
            error=f"provider returned non-string output ({type(output).__name__})",
        )

    scores: list[ScoreResult] = []
    try:
        for scorer_config in case.scorers:
            config = dict(scorer_config)
            name = config.pop("type")
            scores.append(run_scorer(name, output, config))
    except ValueError as exc:
        return CaseResult(case.id, prompt, output, False, 0.0, scores, error=f"scorer error: {exc}")

    score = sum(s.score for s in scores) / len(scores) if scores else 0.0
    passed = all(s.passed for s in scores)
    return CaseResult(case.id, prompt, output, passed, score, scores)


# --- Baselines ---------------------------------------------------------------

def save_baseline(run: RunResult, path: str) -> None:
    """Write ``{case_id: {"passed": bool, "score": float}}`` to ``path``."""
    baseline = {
        r.case_id: {"passed": r.passed, "score": round(r.score, 4)} for r in run.results
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(baseline, handle, indent=2, sort_keys=True)
        handle.write("\n")


def load_baseline(path: str) -> dict:
    """Load a baseline file; raises ValueError on bad content."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise ValueError(f"cannot read baseline {path!r}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in baseline {path!r}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"baseline {path!r} must be a JSON object mapping case id -> result")
    return data


def _previous_entry(previous) -> tuple:
    """Normalize one baseline entry, tolerating malformed data.

    A baseline is user-editable JSON, so one bad entry must not kill the
    whole diff (``{"x": true}`` used to raise ``AttributeError`` on
    ``.get()``). A non-dict entry, a non-bool ``passed`` or a non-numeric
    ``score`` is treated as absent -- ``(None, None)`` -- so the case is
    reported ``new`` (or ``missing``) instead of crashing the run.
    """
    if not isinstance(previous, dict):
        return None, None
    was_passed = previous.get("passed")
    if not isinstance(was_passed, bool):
        was_passed = None
    was_score = previous.get("score")
    if isinstance(was_score, bool) or not isinstance(was_score, (int, float)):
        was_score = None
    return was_passed, was_score


def diff_baseline(baseline: dict, run: RunResult) -> list:
    """Compare a run against a baseline; one entry per current/baseline case.

    Entry: {"id", "status", "was_passed", "passed", "was_score", "score"}.
    Status is one of: pass, fail, regression, improvement, new, missing.
    A baseline entry with no usable history (malformed, or ``passed``
    missing) compares as "new", never as a regression or improvement.
    """
    entries = []
    current_ids = {r.case_id for r in run.results}
    for result in run.results:
        previous = baseline.get(result.case_id)
        was_passed, was_score = _previous_entry(previous)
        if previous is None or was_passed is None:
            status = "new"
        elif was_passed and not result.passed:
            status = "regression"
        elif not was_passed and result.passed:
            status = "improvement"
        elif result.passed:
            status = "pass"
        else:
            status = "fail"
        entries.append({
            "id": result.case_id, "status": status,
            "was_passed": was_passed, "passed": result.passed,
            "was_score": was_score, "score": round(result.score, 4),
        })
    for case_id in sorted(baseline):
        if case_id not in current_ids:
            was_passed, was_score = _previous_entry(baseline[case_id])
            entries.append({
                "id": case_id, "status": "missing",
                "was_passed": was_passed, "passed": None,
                "was_score": was_score, "score": None,
            })
    return entries


def has_regression(diff: list) -> bool:
    return any(entry["status"] == "regression" for entry in diff)
