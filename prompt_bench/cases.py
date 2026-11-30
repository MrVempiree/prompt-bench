"""Case-file loading: YAML (subset) or JSON, validated into a Suite."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .yaml_lite import YamlLiteError, loads as yaml_loads

_VARIABLE_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class CaseError(ValueError):
    """Raised when a case file is malformed or a case is invalid."""


@dataclass
class Case:
    id: str
    prompt: str
    variables: dict = field(default_factory=dict)
    scorers: list = field(default_factory=list)
    mock_response: str | None = None

    def render_prompt(self) -> str:
        """Substitute ``{variable}`` placeholders from ``variables``.

        Unknown ``{braces}`` are left untouched, so prompts containing JSON
        or code with braces still work.
        """
        def replace(match):
            name = match.group(1)
            return str(self.variables[name]) if name in self.variables else match.group(0)

        return _VARIABLE_RE.sub(replace, self.prompt)


@dataclass
class Suite:
    provider: str = "mock"
    model: str | None = None
    base_url: str | None = None
    cases: list = field(default_factory=list)


def load_suite(path: str) -> Suite:
    """Load a case file (``.yaml``/``.yml``/``.json``) into a Suite."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise CaseError(f"cannot read case file {path!r}: {exc}") from exc

    if path.endswith(".json"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CaseError(f"invalid JSON in {path!r}: {exc}") from exc
    elif path.endswith((".yaml", ".yml")):
        try:
            data = yaml_loads(text)
        except YamlLiteError as exc:
            raise CaseError(f"invalid YAML in {path!r}: {exc}") from exc
    else:
        raise CaseError(f"unsupported case file extension for {path!r} (use .yaml, .yml or .json)")

    if not isinstance(data, dict):
        raise CaseError(f"case file {path!r} must contain a mapping at the top level")
    raw_cases = data.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise CaseError(f"case file {path!r} must contain a non-empty 'cases' list")

    cases = []
    seen_ids = set()
    for index, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            raise CaseError(f"case #{index} in {path!r} must be a mapping")
        case_id = raw.get("id")
        if not case_id:
            raise CaseError(f"case #{index} in {path!r} is missing required 'id'")
        if case_id in seen_ids:
            raise CaseError(f"duplicate case id {case_id!r} in {path!r}")
        seen_ids.add(case_id)
        prompt = raw.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise CaseError(f"case {case_id!r} is missing required non-empty 'prompt'")
        scorers = raw.get("scorers") or []
        if not isinstance(scorers, list) or not scorers:
            raise CaseError(f"case {case_id!r} must define at least one scorer")
        for scorer in scorers:
            if not isinstance(scorer, dict) or "type" not in scorer:
                raise CaseError(f"case {case_id!r} has a scorer without a 'type'")
        cases.append(Case(
            id=str(case_id),
            prompt=prompt,
            variables=dict(raw.get("variables") or {}),
            scorers=scorers,
            mock_response=raw.get("mock_response"),
        ))

    return Suite(
        provider=str(data.get("provider", "mock")),
        model=data.get("model"),
        base_url=data.get("base_url"),
        cases=cases,
    )
