"""Git-versioned YAML prompt registry."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    model_compat: list[str]
    output_schema_ref: str
    system: str
    template: str

    def render(self, **kwargs: Any) -> str:
        return self.template.format(**kwargs)


class PromptRegistry:
    """Loads versioned YAML prompts from prompts/ directory."""

    def __init__(self, prompts_dir: Path = Path("prompts")) -> None:
        self.prompts_dir = Path(prompts_dir)
        self._cache: dict[tuple[str, str], PromptTemplate] = {}

    def get(self, name: str, version: str = "v1") -> PromptTemplate:
        key = (name, version)
        if key in self._cache:
            return self._cache[key]

        candidate = self.prompts_dir / f"{name}_{version}.yaml"
        if not candidate.exists():
            raise FileNotFoundError(f"Prompt file not found: {candidate}")

        raw: dict[str, Any] = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
        tmpl = PromptTemplate(
            name=str(raw["name"]),
            version=str(raw["version"]),
            model_compat=[str(x) for x in raw.get("model_compat", [])],
            output_schema_ref=str(raw.get("output_schema_ref", "")),
            system=str(raw["system"]).strip(),
            template=str(raw["template"]).strip(),
        )
        self._cache[key] = tmpl
        return tmpl

    def list_available(self) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        if not self.prompts_dir.exists():
            return out
        for p in sorted(self.prompts_dir.glob("*.yaml")):
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            out.append(
                {
                    "name": str(raw.get("name", p.stem)),
                    "version": str(raw.get("version", "v1")),
                    "file": p.name,
                }
            )
        return out
