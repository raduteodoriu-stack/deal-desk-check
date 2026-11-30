"""DD-007 fixtures (DEC-21 decision 6): record real responses once, replay them offline.

    tests/fixtures/llm/<provider>/<prompt_version>/<case>_<clause>.json      run 1
    tests/fixtures/llm/<provider>/<prompt_version>/<case>_<clause>_r2.json   comparison runs 2, 3

A fixture holds every call of one extraction (first call plus any repairs): the
redacted request as sent, the raw answer, tokens, cost and latency. Never a key,
never a header. Replay refuses a fixture whose recorded request differs from what
the current prompt builds, so a prompt change can't silently reuse old answers.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .base import PROMPT_VERSION, Completion, Provider, Usage

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures" / "llm"
FIXTURE_SCHEMA = "llm_fixture/v1"


class FixtureError(Exception):
    pass


def fixture_path(provider: str, case_id: str, clause_id: str, run: int = 1,
                 prompt_version: str = PROMPT_VERSION, root: Path = FIXTURES) -> Path:
    suffix = "" if run == 1 else f"_r{run}"
    return root / provider / prompt_version / f"{case_id}_{clause_id}{suffix}.json"


class ReplayProvider(Provider):
    """Answers from a recorded fixture, call by call. Makes no network call."""

    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise FixtureError(f"no recorded fixture {path.relative_to(REPO) if path.is_relative_to(REPO) else path}")
        self.fixture = json.loads(path.read_text(encoding="utf-8"))
        if self.fixture.get("fixture_schema") != FIXTURE_SCHEMA:
            raise FixtureError(f"{path.name}: not an {FIXTURE_SCHEMA} file")
        self.path = path
        self.name = self.fixture["provider"]
        self.model = self.fixture["model"]
        self._calls = list(self.fixture["calls"])
        self._i = 0

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:
        if self._i >= len(self._calls):
            raise FixtureError(f"{self.path.name}: the run needs more calls than were recorded")
        call = self._calls[self._i]
        self._i += 1
        if call["request_messages"] != messages:
            raise FixtureError(f"{self.path.name}: recorded request differs from the current prompt "
                               "(stale fixture; re-record with --live --record)")
        u = call["usage"]
        return Completion(call["content"], Usage(u["input_tokens"], u["output_tokens"], Decimal(u["cost_eur"])),
                          call["latency_ms"], self.model)

    def estimate(self, messages: list[dict[str, str]]) -> Decimal:
        return Decimal("0")


class RecordingProvider(Provider):
    """Wraps a live provider and keeps every call so it can be saved as a fixture."""

    def __init__(self, inner: Provider) -> None:
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.live = inner.live
        self.calls: list[dict[str, Any]] = []

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return self.inner.cost(input_tokens, output_tokens)

    def estimate(self, messages: list[dict[str, str]]) -> Decimal:
        return self.inner.estimate(messages)

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:
        c = self.inner.complete(messages, schema)
        self.model = c.model or self.model
        self.calls.append({"request_messages": messages, "content": c.content,
                           "usage": c.usage.to_json(), "latency_ms": c.latency_ms})
        return c

    def save(self, path: Path, case_id: str, clause_id: str, run: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"fixture_schema": FIXTURE_SCHEMA, "provider": self.name, "model": self.model,
                "prompt_version": PROMPT_VERSION, "case_id": case_id, "clause_id": clause_id, "run": run,
                "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "synthetic_data": True, "calls": self.calls}
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
