"""DD-007 provider interface: one call per queued clause, retries, spend guard, usage.

    Provider.complete(messages, response_schema) -> Completion   (one HTTP call)
    extract(task, provider, ...)                  -> ExtractionResult

`extract` is the only place that talks to a provider. It
1. redacts known names and emails (redact.py),
2. checks the spend guard before every call (stop at LLM_BUDGET_EUR, default 4 EUR),
3. calls the provider, retrying 429 / timeout / 5xx with backoff (3 tries in all),
4. validates the JSON against the per-clause schema and sends the errors back up to
   2 times (repair calls),
5. checks every snippet verbatim against the clause and restores the real names.

The LLM fills fields. It never decides PASS / REVIEW / BLOCK (that is DD-008). The
only outcome this module sets is the pipeline status: `ok`, `extraction_failed`
(still invalid after 2 repairs) or `pipeline_error` (provider unreachable after
retries, or the spend guard stopped the run). Both failures park the contract as REVIEW.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Callable

from .clauses import ClauseTask, build_messages, repair_message
from .redact import Redactor
from .verify import VerifiedClause, parse_json, response_schema, schema_errors, verify_answer

PROMPT_VERSION = "extract_v2"   # DEC-40; v1 kept in prompts/ for the record
MAX_REPAIRS = 2
MAX_TRIES = 3            # first try + 2 retries on 429 / timeout / 5xx
BACKOFF_SECONDS = (1.0, 2.0)
LOG_RETENTION_DAYS = 30  # DD-001
EUR_CENT_4 = Decimal("0.000001")   # micro-euro: free-tier calls cost fractions of a cent


# ---------------------------------------------------------------- errors


class ProviderError(Exception):
    """The provider could not answer. `retryable` marks 429, timeouts and 5xx."""

    def __init__(self, message: str, *, retryable: bool, status: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class BudgetExceeded(Exception):
    """The spend guard refused the next call."""


# ---------------------------------------------------------------- data


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_eur: Decimal = Decimal("0")

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_eur += other.cost_eur

    def to_json(self) -> dict[str, Any]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "cost_eur": str(self.cost_eur.quantize(EUR_CENT_4, rounding=ROUND_HALF_UP))}


@dataclass
class Completion:
    content: str
    usage: Usage
    latency_ms: int
    model: str


@dataclass
class ExtractionResult:
    deal_id: str
    clause_id: str
    provider: str
    model: str
    prompt_version: str
    status: str                      # ok | extraction_failed | pipeline_error
    verified: VerifiedClause | None
    repairs: int = 0
    calls: int = 0
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    errors: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "clause_id": self.clause_id, "provider": self.provider, "model": self.model,
            "prompt_version": self.prompt_version, "status": self.status,
        }
        if self.verified is not None:
            out.update(self.verified.to_json())
        out.update({"repairs": self.repairs, "calls": self.calls, "usage": self.usage.to_json(),
                    "latency_ms": self.latency_ms, "errors": self.errors})
        return out


# ---------------------------------------------------------------- providers


class Provider:
    """Thin adapter. Subclasses do one HTTP call and report tokens; nothing else."""

    name = "base"
    model = ""
    live = False   # True only for providers that send data off this process

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:  # pragma: no cover
        raise NotImplementedError

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return Decimal("0")

    def estimate(self, messages: list[dict[str, str]]) -> Decimal:
        """Upper-bound guess for the spend guard: 1 token per 3 characters in, 1,000 tokens out."""
        chars = sum(len(m["content"]) for m in messages)
        return self.cost(chars // 3 + 1, 1000)


# ---------------------------------------------------------------- spend guard


class Ledger:
    """Running total of LLM spend. Live runs append to logs/llm/spend.jsonl (git-ignored)."""

    def __init__(self, path: Path | None, budget_eur: Decimal) -> None:
        self.path = path
        self.budget = budget_eur
        self.total = Decimal("0")
        if path is not None and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.total += Decimal(json.loads(line)["cost_eur"])

    def check(self, next_cost: Decimal) -> None:
        if self.total + next_cost >= self.budget:
            raise BudgetExceeded(
                f"Spend guard: {self.total:.4f} EUR spent + {next_cost:.4f} EUR for the next call "
                f"would reach the {self.budget} EUR limit (LLM_BUDGET_EUR). Run stopped; nothing more is sent.")

    def record(self, entry: dict[str, Any], cost: Decimal) -> None:
        self.total += cost
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({**entry, "cost_eur": str(cost)}, ensure_ascii=False) + "\n")


def purge_old_logs(log_dir: Path, now: datetime | None = None, days: int = LOG_RETENTION_DAYS) -> list[Path]:
    """Delete request/response logs older than the DD-001 retention (30 days). The ledger is kept."""
    if not log_dir.exists():
        return []
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    removed = []
    for p in log_dir.glob("*.json"):
        if datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) < cutoff:
            p.unlink()
            removed.append(p)
    return removed


# ---------------------------------------------------------------- one call with retries


def call_with_retry(provider: Provider, messages: list[dict[str, str]], schema: dict[str, Any],
                    sleep: Callable[[float], None] = time.sleep) -> Completion:
    last: ProviderError | None = None
    for attempt in range(MAX_TRIES):
        try:
            return provider.complete(messages, schema)
        except ProviderError as exc:
            if not exc.retryable:
                raise
            last = exc
            if attempt < MAX_TRIES - 1:
                sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
    assert last is not None
    raise last


# ---------------------------------------------------------------- extract one clause


def extract(task: ClauseTask, provider: Provider, ledger: Ledger, *,
            redactor: Redactor | None = None, sleep: Callable[[float], None] = time.sleep,
            log: Callable[[dict[str, Any]], None] | None = None) -> ExtractionResult:
    redactor = redactor or Redactor.for_task(task)
    sent_task = redactor.redact_task(task)
    schema = response_schema(task.fields)
    messages = build_messages(sent_task)
    result = ExtractionResult(task.deal_id, task.clause_id, provider.name, provider.model,
                              PROMPT_VERSION, "pipeline_error", None)
    for round_no in range(MAX_REPAIRS + 1):
        try:
            ledger.check(provider.estimate(messages))
            completion = call_with_retry(provider, messages, schema, sleep=sleep)
        except BudgetExceeded as exc:
            result.errors.append(str(exc))
            return result
        except ProviderError as exc:
            tries = f"after {MAX_TRIES} tries" if exc.retryable else "not retried"
            result.errors.append(f"provider error ({tries}): {exc}")
            return result
        result.calls += 1
        result.model = completion.model or result.model
        result.usage.add(completion.usage)
        result.latency_ms += completion.latency_ms
        ledger.record({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "provider": provider.name, "model": result.model, "prompt_version": PROMPT_VERSION,
                       "deal_id": task.deal_id, "clause_id": task.clause_id,
                       "input_tokens": completion.usage.input_tokens,
                       "output_tokens": completion.usage.output_tokens}, completion.usage.cost_eur)
        if log is not None:
            log({"deal_id": task.deal_id, "clause_id": task.clause_id, "round": round_no,
                 "provider": provider.name, "model": result.model, "prompt_version": PROMPT_VERSION,
                 "request_redacted": messages, "response_redacted": completion.content,
                 "usage": completion.usage.to_json(), "latency_ms": completion.latency_ms})
        answer, errors = parse_json(completion.content)
        if answer is not None:
            errors = schema_errors(answer, schema)
        if not errors:
            result.verified = verify_answer(answer, task, redactor)
            result.status = "ok"
            return result
        result.errors = errors
        if round_no < MAX_REPAIRS:
            result.repairs += 1
            messages = messages + [{"role": "assistant", "content": completion.content},
                                   {"role": "user", "content": repair_message(errors)}]
    result.status = "extraction_failed"
    return result
