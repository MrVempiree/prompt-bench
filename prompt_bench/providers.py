"""Providers: pluggable backends that turn a prompt into model output.

- ``MockProvider`` — deterministic, offline, no key, no network. Returns the
  case's ``mock_response`` when set, otherwise a predictable canned reply.
  This is what tests and offline runs use.
- ``OpenAICompatibleProvider`` — POSTs to any OpenAI-compatible
  ``/chat/completions`` endpoint (OpenAI, Ollama, LM Studio, …) using only
  ``urllib`` from the standard library. The API key comes from the
  ``PROMPT_BENCH_API_KEY`` (or ``OPENAI_API_KEY``) environment variable
  only -- there is no CLI flag for it, because a key on the command line
  lands in shell history. Never from a case file.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class ProviderError(Exception):
    """Raised when a provider cannot produce output for a case."""


class MockProvider:
    """Deterministic offline provider.

    If the case defines ``mock_response`` that exact string is returned.
    Otherwise a fixed template reply is built from the rendered prompt, so
    runs are reproducible and need no network or key.
    """

    name = "mock"

    def generate(self, prompt: str, case: dict) -> str:
        mock_response = case.get("mock_response")
        if mock_response is not None:
            return str(mock_response)
        return f"Mock response to: {prompt}"


class OpenAICompatibleProvider:
    """OpenAI-compatible ``/chat/completions`` provider over plain HTTPS."""

    name = "openai"

    def __init__(self, model: str = "gpt-4o-mini", base_url: str = "https://api.openai.com/v1",
                 api_key: str | None = None, timeout: int = 60):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or os.environ.get("PROMPT_BENCH_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not self.api_key:
            raise ProviderError(
                "no API key: set PROMPT_BENCH_API_KEY (or OPENAI_API_KEY); "
                "never put keys in case files"
            )
        self.timeout = timeout

    def generate(self, prompt: str, case: dict) -> str:
        payload = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ProviderError(f"provider returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"could not reach provider at {self.base_url}: {exc.reason}") from exc
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"unexpected provider response shape: {body!r}") from exc


def build_provider(name: str, model: str | None = None, base_url: str | None = None,
                   api_key: str | None = None):
    """Build a provider by name (``mock`` or ``openai``)."""
    if name == "mock":
        return MockProvider()
    if name == "openai":
        return OpenAICompatibleProvider(
            model=model or "gpt-4o-mini",
            base_url=base_url or "https://api.openai.com/v1",
            api_key=api_key,
        )
    raise ProviderError(f"unknown provider {name!r}; available: mock, openai")
