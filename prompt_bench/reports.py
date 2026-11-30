"""Reports: terminal table, JSON and Markdown renderers for a RunResult."""

from __future__ import annotations

import json

from .runner import RunResult


def render_table(run: RunResult, diff: list | None = None) -> str:
    """Plain-text table for the terminal."""
    diff_by_id = {entry["id"]: entry["status"] for entry in diff} if diff else {}
    lines = [
        f"prompt-bench  {run.passed_count}/{run.total} passed "
        f"({run.pass_rate * 100:.1f}%)  in {run.duration_seconds:.2f}s",
        "",
        f"{'CASE':<28} {'PASS':<6} {'SCORE':<7} {'STATUS':<12} DETAIL",
        "-" * 100,
    ]
    for result in run.results:
        mark = "PASS" if result.passed else "FAIL"
        status = diff_by_id.get(result.case_id, "")
        detail = "; ".join(s.detail for s in result.scores) or (result.error or "")
        lines.append(
            f"{result.case_id:<28} {mark:<6} {result.score:<7.2f} {status:<12} {detail}"
        )
    if run.results and any(r.error for r in run.results):
        lines.append("")
        for result in run.results:
            if result.error:
                lines.append(f"ERROR {result.case_id}: {result.error}")
    return "\n".join(lines) + "\n"


def render_json(run: RunResult, diff: list | None = None) -> str:
    """Machine-readable JSON report."""
    payload = run.to_dict()
    if diff is not None:
        payload["baseline_diff"] = diff
    return json.dumps(payload, indent=2) + "\n"


def render_markdown(run: RunResult, diff: list | None = None) -> str:
    """Markdown report, suitable for pasting into a PR or README."""
    diff_by_id = {entry["id"]: entry["status"] for entry in diff} if diff else {}
    lines = [
        "# prompt-bench report",
        "",
        f"**{run.passed_count}/{run.total} passed ({run.pass_rate * 100:.1f}%)** "
        f"in {run.duration_seconds:.2f}s",
        "",
        "| Case | Result | Score | Baseline | Detail |",
        "| --- | --- | --- | --- | --- |",
    ]
    for result in run.results:
        mark = "✅ pass" if result.passed else "❌ fail"
        status = diff_by_id.get(result.case_id, "—")
        detail = "; ".join(s.detail for s in result.scores) or (result.error or "")
        lines.append(
            f"| `{result.case_id}` | {mark} | {result.score:.2f} | {status} | {detail} |"
        )
    lines.append("")
    return "\n".join(lines)
