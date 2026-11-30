"""DD-007 settings from `.env` (git-ignored) and the environment. Never logs a value.

Variables (see `.env.example`):
    MISTRAL_API_KEY                 default provider key (Mistral "Experiment" plan)
    MISTRAL_MODEL                   e.g. mistral-small-latest
    MISTRAL_PRICE_EUR_PER_MTOK_IN   price per million input tokens, from mistral.ai/pricing
    MISTRAL_PRICE_EUR_PER_MTOK_OUT  price per million output tokens
    OLLAMA_HOST                     e.g. http://localhost:11434
    OLLAMA_MODEL                    comparison model, e.g. llama3.1:8b
    LLM_BUDGET_EUR                  hard stop for the running total (4 = 1 EUR under the 5 EUR cap)

Model names and prices live here, not in code (DD-007 acceptance criterion).
The spend guard counts Mistral calls at the configured price even on the free plan,
so the guard still protects the cap if billing is ever switched on.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENV_FILE = REPO / ".env"
DEFAULT_BUDGET_EUR = Decimal("4")


class ConfigError(Exception):
    """A setting is missing or malformed. The message names the variable, never its value."""


def read_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """Minimal KEY=VALUE reader (no dependency). Comments and blank lines are skipped."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Settings:
    values: dict[str, str]

    @classmethod
    def load(cls, env_file: Path = ENV_FILE, environ: dict[str, str] | None = None) -> "Settings":
        merged = read_env_file(env_file)
        merged.update({k: v for k, v in (os.environ if environ is None else environ).items() if v != ""})
        return cls(merged)

    def get(self, name: str, default: str | None = None) -> str | None:
        value = self.values.get(name, "")
        return value if value != "" else default

    def require(self, name: str) -> str:
        value = self.get(name)
        if value is None:
            raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
        return value

    def decimal(self, name: str, default: Decimal | None = None) -> Decimal:
        raw = self.get(name)
        if raw is None:
            if default is None:
                raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
            return default
        try:
            value = Decimal(raw)
        except InvalidOperation as exc:
            raise ConfigError(f"{name} is not a number.") from exc
        if value < 0:
            raise ConfigError(f"{name} must not be negative.")
        return value

    @property
    def budget_eur(self) -> Decimal:
        return self.decimal("LLM_BUDGET_EUR", DEFAULT_BUDGET_EUR)
