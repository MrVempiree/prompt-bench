# Security Policy

## Reporting a vulnerability

If you find a security issue in prompt-bench, please report it privately
instead of opening a public issue:

- Email: **mrvempiree@gmail.com** with the subject `prompt-bench security report`
- Or open a private security advisory on GitHub (Security → Report a vulnerability)

Include a description of the issue, steps to reproduce, and the impact you
expect. I will acknowledge your report and work on a fix; please allow a
reasonable time before any public disclosure.

## Scope

In scope: the `prompt_bench` package, the CLI, case-file parsing, and the
provider code in this repository.

## API keys

prompt-bench never asks for API keys in case files, and keys must never be
committed to git. Use the `PROMPT_BENCH_API_KEY` (or `OPENAI_API_KEY`)
environment variable or the `--api-key` CLI flag. If you accidentally commit
a key, revoke it immediately at your provider and rotate it — removing it
from git history alone is not enough, since the key may already be copied.

## Out of scope

- Vulnerabilities in third-party LLM providers or their APIs.
- Issues caused by running prompt-bench against untrusted case files from
  unknown sources (case files are code-adjacent input: only run files you
  trust, as prompts and scorer configs are executed against your provider).
