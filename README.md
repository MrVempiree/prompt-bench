# prompt-bench

![prompt-bench banner](banner.svg)

**Prompt testing & evaluation harness with scored outputs — stdlib only, no third-party dependencies.**

Define test cases in YAML or JSON (prompt template, variables, provider, scoring criteria), run them against a provider, and get per-case scores, an aggregate pass rate, and a regression diff against a saved baseline. Reports come as a terminal table, JSON, or Markdown.

> Not affiliated with Microsoft's [PromptBench](https://github.com/microsoft/promptbench) (a PyTorch LLM-evaluation library) or any other similarly named tool. `prompt-bench` is a separate, lightweight CLI harness: it runs a handful of prompt cases against one provider and scores the outputs deterministically.

## Features

- **7 scorers** — `exact`, `contains`, `regex`, `json_valid`, `length`, `forbidden`, `keyword_coverage` (partial credit via a threshold)
- **Pluggable providers** — a deterministic **offline mock provider** (no network, no key) and an **OpenAI-compatible HTTP provider** (OpenAI, Ollama, LM Studio, …) with a BYO API key from an environment variable
- **Baseline regression diffs** — `--baseline` flags regressions, improvements, new and missing cases; `--save-baseline` records a new baseline
- **Three report formats** — terminal table, JSON, Markdown; exit code `1` on any failure or regression, so it fits in CI
- **Zero dependencies** — Python 3.11+ standard library only (includes a small YAML-subset parser, so no PyYAML is needed)

## Install

```bash
git clone https://github.com/MrVempiree/prompt-bench.git
cd prompt-bench
pip install -e .
```

Requires Python 3.11+. No other packages are needed.

## Usage

```bash
# Run the bundled example cases (fully offline, mock provider)
prompt-bench run examples/cases.yaml

# Save a baseline, then diff later runs against it
prompt-bench run examples/cases.yaml --baseline baseline.json --save-baseline
prompt-bench run examples/cases.yaml --baseline baseline.json

# JSON / Markdown reports
prompt-bench run examples/cases.yaml --format json --output report.json
prompt-bench run examples/cases.yaml --format markdown --output report.md

# List the available scorers
prompt-bench list-scorers
```

Real output from `prompt-bench run examples/cases.yaml` (2026-11-30):

```
prompt-bench  5/5 passed (100.0%)  in 0.00s

CASE                         PASS   SCORE   STATUS       DETAIL
----------------------------------------------------------------------------------------------------
greeting                     PASS   1.00                 output contains 'Ada'; length 29 within >=5 and <=200
json_answer                  PASS   1.00                 output is valid JSON; output contains 'Paris'
summarise_python             PASS   1.00                 3/3 keywords present; no forbidden phrases present
exact_maths                  PASS   1.00                 output equals expected; pattern '^\\d+$' matched
default_mock_reply           PASS   1.00                 output contains 'Mock response'
```

### Using a real provider

```bash
export PROMPT_BENCH_API_KEY="sk-..."
prompt-bench run cases.yaml --provider openai --model gpt-4o-mini
```

`--base-url` points at any OpenAI-compatible endpoint (e.g. `http://localhost:11434/v1` for Ollama). Never put API keys in case files — the key is read from `PROMPT_BENCH_API_KEY` (or `OPENAI_API_KEY`) only; there is no `--api-key` flag, because a key on the command line lands in shell history.

## Case-file format

```yaml
provider: mock            # mock | openai (CLI --provider overrides this)
model: gpt-4o-mini        # openai provider only
base_url: https://api.openai.com/v1

cases:
  - id: greeting
    prompt: "Say hello to {name}."
    variables:
      name: Ada
    mock_response: "Hello, Ada! Nice to meet you."   # mock provider only
    scorers:
      - type: contains
        value: "Ada"
      - type: length
        min: 5
        max: 200
```

Case files can be YAML (`.yaml`/`.yml`) or JSON (`.json`). `{variable}` placeholders in `prompt` are substituted from `variables`; unknown `{braces}` (e.g. JSON in a prompt) are left untouched. Each case needs a unique `id`, a non-empty `prompt`, and at least one scorer.

## Scorers

| Scorer | Config | Behaviour |
| --- | --- | --- |
| `exact` | `expected`, `case_sensitive` (default `true`) | Output must equal `expected` exactly (after stripping) |
| `contains` | `value`, `case_sensitive` | `value` must appear in the output |
| `regex` | `pattern`, `timeout` (seconds, default `2`) | `pattern` must match the output; a pattern that does not finish within `timeout` fails the case instead of hanging the run |
| `json_valid` | — | Output must parse as valid JSON |
| `length` | `min` and/or `max` | Output length (characters) must be within bounds |
| `forbidden` | `phrases`, `case_sensitive` | None of `phrases` may appear in the output |
| `keyword_coverage` | `keywords`, `threshold` (default `1.0`), `case_sensitive` | At least `threshold` of `keywords` must appear; score is the fraction present |

## Baseline diff

A baseline is a JSON file mapping case id to `{"passed": bool, "score": float}`. Each case in a diff run is classified as `pass`, `fail`, `regression` (passed before, fails now), `improvement`, `new`, or `missing`. Regressions are printed to stderr and make the command exit `1`.

## Project layout

```
prompt_bench/
  cli.py        # argparse CLI: run / list-scorers
  cases.py      # case-file loading + {variable} template rendering
  yaml_lite.py  # minimal YAML-subset parser (stdlib only)
  scorers.py    # the 7 scorers
  providers.py  # mock + OpenAI-compatible providers
  runner.py     # execution, scoring, baseline save/diff
  reports.py    # table / JSON / Markdown reports
examples/       # case files that run fully offline with the mock provider
tests/          # unittest suites
```

## Verified status

- **80 tests, 80 passing** — `python3 -m pytest -q` — verified 2026-12-02 (Python 3.12.3).
- Example suites pass end to end offline: `examples/cases.yaml` 5/5, `examples/cases.json` 2/2; baseline save → diff → regression exit code verified.
- No stars, users, or usage numbers are claimed anywhere in this repo — it is a new project.

## License

MIT — see [LICENSE](LICENSE).
