"""Command-line interface for prompt-bench.

Usage:
    prompt-bench run cases.yaml
    prompt-bench run cases.yaml --baseline baseline.json --save-baseline
    prompt-bench run cases.yaml --format markdown --output report.md
    prompt-bench list-scorers
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .cases import CaseError, load_suite
from .providers import ProviderError, build_provider
from .reports import render_json, render_markdown, render_table
from .runner import diff_baseline, has_regression, load_baseline, run_suite, save_baseline
from .scorers import DESCRIPTIONS, SCORERS


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prompt-bench",
        description="Prompt testing & evaluation harness (stdlib only).",
    )
    parser.add_argument("--version", action="version", version=f"prompt-bench {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run a case file against a provider.")
    run.add_argument("cases", help="Case file (.yaml, .yml or .json).")
    run.add_argument("--provider", default=None,
                     help="Provider to use (mock, openai). Defaults to the case file's provider.")
    run.add_argument("--model", default=None, help="Model name (openai provider).")
    run.add_argument("--base-url", default=None, help="Base URL for OpenAI-compatible APIs.")
    run.add_argument("--api-key", default=None,
                     help="API key (prefer PROMPT_BENCH_API_KEY env var; never put keys in case files).")
    run.add_argument("--baseline", default=None, help="Baseline JSON file to diff against.")
    run.add_argument("--save-baseline", action="store_true",
                     help="Write the current run as the baseline (use with --baseline).")
    run.add_argument("--format", choices=["table", "json", "markdown"], default="table",
                     help="Report format (default: table).")
    run.add_argument("--output", default=None, help="Write the report to this file.")

    sub.add_parser("list-scorers", help="List the available scorers.")
    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        suite = load_suite(args.cases)
    except CaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    provider_name = args.provider or suite.provider
    try:
        provider = build_provider(provider_name, model=args.model or suite.model,
                                  base_url=args.base_url or suite.base_url,
                                  api_key=args.api_key)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    run = run_suite(suite, provider)

    diff = None
    if args.baseline:
        if args.save_baseline:
            try:
                save_baseline(run, args.baseline)
            except OSError as exc:
                print(f"error: cannot write baseline: {exc}", file=sys.stderr)
                return 2
            print(f"baseline saved to {args.baseline}")
        else:
            try:
                baseline = load_baseline(args.baseline)
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            diff = diff_baseline(baseline, run)
            regressions = [e for e in diff if e["status"] == "regression"]
            if regressions:
                print(f"regression detected in: {', '.join(e['id'] for e in regressions)}",
                      file=sys.stderr)

    if args.format == "json":
        report = render_json(run, diff)
    elif args.format == "markdown":
        report = render_markdown(run, diff)
    else:
        report = render_table(run, diff)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as handle:
                handle.write(report)
        except OSError as exc:
            print(f"error: cannot write report: {exc}", file=sys.stderr)
            return 2
        print(f"report written to {args.output}")
    else:
        print(report, end="")

    if not run.all_passed:
        return 1
    if diff is not None and has_regression(diff):
        return 1
    return 0


def _cmd_list_scorers(_args: argparse.Namespace) -> int:
    print("Available scorers:")
    for name in sorted(SCORERS):
        print(f"  {name:<18} {DESCRIPTIONS[name]}")
    return 0


def main(argv: list | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "list-scorers":
        return _cmd_list_scorers(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
