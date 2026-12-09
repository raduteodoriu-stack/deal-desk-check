"""DD-009: one contract check as a function, for the n8n workflow (DEC-68 A).

n8n does the Salesforce reads and writes; this module decides. Two pure steps:

plan(opportunities, links)   which deals need a check now, and their run number (DEC-67 A, DEC-70 A).
    A deal needs one when it is Closed Won, not Booked, has a contract File, and the File's latest
    version has no Contract_Check__c yet (Contract_Version_Id__c). Same version twice = no new check.

check(request)               pre-check (DD-014) -> extraction (DD-007) -> compare (DD-008) on the
    contract text n8n downloaded, and returns the two Salesforce request bodies n8n sends as they are.

Where the data comes from:
- contract text: the File on the Opportunity (ContentVersion), downloaded by n8n;
- Opportunity figures (Booked ARR, ACV, TCV, term, close date, concession): Salesforce, as n8n read them,
  so C-10 compares the contract with what is in the org;
- approved quote and Account: the deal's folder under tests/deals/. The org holds Quotes only for the
  QT routing cases (DD-005); the DL deals were loaded without one, so the approved quote is read from the
  same files DD-008 uses. Card note in DD-009.

Extraction (DEC-72 A): for each clause the pre-check queues, the recorded answer is replayed when the
request is the same as when it was recorded; otherwise Mistral is called live, under the spend guard
(LLM_BUDGET_EUR, running total in logs/llm/spend.jsonl). DD_LLM_LIVE=0 turns the live call off: the clause
then comes back as a pipeline error and the check is REVIEW, never PASS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from dealdesk.compare.decide import evaluate
from dealdesk.compare.export_sf import check_row, finding_rows
from dealdesk.compare.load import build
from dealdesk.precheck.run import Precheck
from dealdesk.rules import Rules, load_rules
from extractor.base import Completion, Ledger, Provider, ProviderError, Usage, extract
from extractor.clauses import Catalog, tasks_from
from extractor.config import ConfigError, Settings
from extractor.replay import FixtureError, ReplayProvider, fixture_path
from extractor.run import DEFAULT_PROVIDER, SPEND_LEDGER, deal_report, live_provider, merge

REPO = Path(__file__).resolve().parents[2]
DEALS = REPO / "tests" / "deals"
RULES = REPO / "rules" / "deal_desk_rules_v1.4.json"
SCHEMA = "pipeline_check/v1"
CONTRACT_TITLE = re.compile(r"^Contract\b", re.IGNORECASE)   # File title the upload script uses
OPEN_STATUSES = ("Checking", "Review", "Blocked", "Sent Back")  # Booked and Ready to Book are never re-checked
_DEAL_ID = re.compile(r"^DL-\d{2}$")
_RUN = re.compile(r"-R(\d{3})$")


class CheckError(Exception):
    """The request can't be checked (bad input, unknown deal). n8n parks the deal as REVIEW."""


# ---------------------------------------------------------------- plan (DEC-67 A, DEC-70 A)


def _records(soql_result: Any) -> list[dict[str, Any]]:
    """Accepts a REST query response ({"records": [...]}) or a bare list."""
    if isinstance(soql_result, dict):
        return list(soql_result.get("records") or [])
    return list(soql_result or [])


def next_run_no(check_keys: list[str]) -> int:
    nums = [int(m.group(1)) for k in check_keys if k and (m := _RUN.search(k))]
    return max(nums, default=0) + 1


def plan(opportunities: Any, links: Any) -> list[dict[str, Any]]:
    """Work list for this poll, one entry per deal whose newest contract version is unchecked.

    opportunities: SOQL result of
        SELECT Id, Deal_Id__c, Booking_Status__c, StageName, ..., (SELECT Check_Key__c,
        Contract_Version_Id__c FROM Contract_Checks__r) FROM Opportunity WHERE ...
    links: SOQL result of
        SELECT LinkedEntityId, ContentDocument.Title, ContentDocument.LatestPublishedVersionId
        FROM ContentDocumentLink WHERE LinkedEntityId IN (...)
    """
    latest: dict[str, tuple[str, str]] = {}
    for ln in _records(links):
        doc = ln.get("ContentDocument") or {}
        title, version = doc.get("Title") or "", doc.get("LatestPublishedVersionId")
        if version and CONTRACT_TITLE.search(title):
            # one contract File per deal; a corrected contract is uploaded as a new version of it.
            # If someone attached two, the higher version ID (the newer upload) wins.
            prev = latest.get(ln["LinkedEntityId"])
            if prev is None or version > prev[0]:
                latest[ln["LinkedEntityId"]] = (version, title)
    work: list[dict[str, Any]] = []
    for opp in _records(opportunities):
        if opp.get("StageName") != "Closed Won" or opp.get("Booking_Status__c") not in OPEN_STATUSES:
            continue
        if opp["Id"] not in latest:
            continue
        checks = _records(opp.get("Contract_Checks__r"))
        version, title = latest[opp["Id"]]
        if any(c.get("Contract_Version_Id__c") == version for c in checks):
            continue  # this version is already checked (idempotent: same file, no second check)
        work.append({"opportunity_id": opp["Id"], "deal_id": opp.get("Deal_Id__c"),
                     "content_version_id": version, "file_title": title,
                     "run_no": next_run_no([c.get("Check_Key__c") for c in checks]), "opportunity": opp})
    return sorted(work, key=lambda w: w["deal_id"] or "")


# ---------------------------------------------------------------- extraction: replay, else live (DEC-72 A)


class ReplayOrLive(Provider):
    """Replays the recorded answer while the request matches it; otherwise asks the live provider.

    `source` says which one answered ("replay" or "live"), for the result and the Slack message.
    """

    def __init__(self, path: Path, live: Callable[[], Provider] | None) -> None:
        self._live_factory = live
        self._live: Provider | None = None
        try:
            self._replay: ReplayProvider | None = ReplayProvider(path)
            self.name, self.model = self._replay.name, self._replay.model
        except FixtureError:
            self._replay = None
            self.name, self.model = DEFAULT_PROVIDER, "live"
        self.source = "replay" if self._replay else "live"

    def _get_live(self) -> Provider:
        if self._live is None:
            if self._live_factory is None:
                raise ProviderError("no recorded answer matches this contract and live LLM calls are off "
                                    "(DD_LLM_LIVE=0)", retryable=False)
            try:
                self._live = self._live_factory()
            except ConfigError as exc:
                raise ProviderError(f"live LLM not configured: {exc}", retryable=False) from exc
            self.name, self.model = self._live.name, self._live.model
        return self._live

    def estimate(self, messages: list[dict[str, str]]) -> Decimal:
        if self._replay is not None:
            return Decimal("0")
        try:
            return self._get_live().estimate(messages)
        except ProviderError:
            return Decimal("0")   # complete() raises the same error; the ledger has nothing to guard

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:
        if self._replay is not None:
            try:
                c = self._replay.complete(messages, schema)
                # a replay costs nothing now: zero the recorded cost so the spend ledger stays true
                return Completion(c.content, Usage(c.usage.input_tokens, c.usage.output_tokens, Decimal("0")),
                                  c.latency_ms, c.model)
            except FixtureError:
                self._replay = None   # the contract text changed since recording: ask the model
        self.source = "live"
        return self._get_live().complete(messages, schema)


def extract_case(deal_id: str, report: dict[str, Any], extraction: dict[str, Any], account: dict[str, Any], *,
                 ledger: Ledger, live: Callable[[], Provider] | None) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """DD-007 for the clauses the pre-check queued. Returns (llm_report, merged extraction, sources)."""
    tasks, refused = tasks_from(report, extraction, account, Catalog())
    unsupported = [{"rule": "C-19", "type": "not_read_by_llm", "clause_id": t.clause_id, "slots": t.unsupported}
                   for t in tasks if t.unsupported]
    results, sources = [], []
    holder: Provider | None = None
    for task in tasks:
        provider = ReplayOrLive(fixture_path(DEFAULT_PROVIDER, deal_id, task.clause_id), live)
        results.append(extract(task, provider, ledger))
        sources.append(f"{task.clause_id}:{provider.source}")
        holder = provider
    merged, merge_flags = merge(extraction, results)
    if holder is None:
        holder = Provider()
        holder.name, holder.model = DEFAULT_PROVIDER, "none (no clause queued)"
    return deal_report(deal_id, holder, results, refused, unsupported, merge_flags), merged, sources


# ---------------------------------------------------------------- check


def _num(x: Any) -> str | None:
    if x is None or x == "":
        return None
    return str(Decimal(str(x)).quantize(Decimal("0.01")))


def opportunity_from_sf(base: dict[str, Any], sf: dict[str, Any]) -> dict[str, Any]:
    """The deal's opportunity.json with the figures Salesforce holds now laid over it."""
    out = dict(base)
    for key, sf_field, conv in (("booked_arr", "Booked_ARR__c", _num), ("acv", "ACV__c", _num),
                                ("tcv", "TCV__c", _num), ("concession_value", "Concession_Value__c", _num),
                                ("term_months", "Term_Months__c", lambda v: None if v is None else int(Decimal(str(v)))),
                                ("close_date", "CloseDate", lambda v: v or None),
                                ("booking_status", "Booking_Status__c", lambda v: v or None)):
        if sf_field in sf:
            out[key] = conv(sf.get(sf_field))
    return out


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class Engine:
    """Loaded once per service start."""
    rules: Rules = field(default_factory=lambda: load_rules(RULES))
    precheck: Precheck = field(default_factory=Precheck)
    deals: Path = DEALS


def _run_at() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def check(req: dict[str, Any], engine: Engine, *, ledger: Ledger, live: Callable[[], Provider] | None,
          run_at: str | None = None) -> dict[str, Any]:
    """One work item from plan() plus the contract text -> result and Salesforce request bodies."""
    deal_id = (req.get("deal_id") or "").strip()
    if not _DEAL_ID.match(deal_id):
        raise CheckError(f"deal_id {deal_id!r} is not a DL-nn deal ID")
    folder = engine.deals / deal_id
    if not (folder / "quote.json").exists():
        raise CheckError(f"no approved quote on file for {deal_id}")
    text = req.get("contract_text")
    if not isinstance(text, str) or not text.strip():
        raise CheckError("contract_text is empty (the File could not be read as text)")
    version = req.get("content_version_id") or ""
    run_no = int(req.get("run_no") or 1)
    run_id = f"R{run_no:03d}"
    text = text.replace("\r\n", "\n")

    pre_ext, pre_rep = engine.precheck.run_text(text, deal_id)
    account = _read(folder / "account.json")
    llm, ext, sources = extract_case(deal_id, pre_rep, pre_ext, account, ledger=ledger, live=live)
    opp = opportunity_from_sf(_read(folder / "opportunity.json"), req.get("opportunity") or {})
    result = evaluate(build(deal_id, engine.rules, _read(folder / "quote.json"), opp, account, ext, pre_rep, llm),
                      run_id)
    return to_salesforce(result, version, run_at or _run_at(), sources, llm)


def _check_record(row: dict[str, str], version: str) -> dict[str, Any]:
    rec: dict[str, Any] = {"attributes": {"type": "Contract_Check__c"}}
    for k, v in row.items():
        if k == "Opportunity__r.Deal_Id__c":
            rec["Opportunity__r"] = {"Deal_Id__c": v}
        elif k == "Security_Flag__c":
            rec[k] = v == "true"
        else:
            rec[k] = v
    rec["Contract_Version_Id__c"] = version
    return rec


def _finding_record(row: dict[str, str]) -> dict[str, Any]:
    rec: dict[str, Any] = {"attributes": {"type": "Contract_Check_Finding__c"}}
    for k, v in row.items():
        if k == "Contract_Check__r.Check_Key__c":
            rec["Contract_Check__r"] = {"Check_Key__c": v}
        else:
            rec[k] = v
    return rec


def to_salesforce(result: dict[str, Any], version: str, run_at: str, sources: list[str],
                  llm: dict[str, Any]) -> dict[str, Any]:
    """Result + the bodies for PATCH /composite/sobjects/<object>/<external ID field> (upsert, allOrNone)."""
    row = check_row(result, run_at)
    finds = [_finding_record(r) for r in finding_rows(result)]
    return {
        "schema": SCHEMA,
        "deal_id": result["deal_id"],
        "check_key": result["check_key"],
        "outcome": result["outcome"],
        "failed_rules": result["failed_rules"],
        "summary": row["Summary__c"],
        "security_flag": result["security_flag"],
        "llm": {"calls": llm["totals"]["calls"], "cost_eur": llm["totals"]["cost_eur"], "sources": sources,
                "status": llm["status"], "review_reasons": llm["review_reasons"]},
        "check_body": {"allOrNone": True, "records": [_check_record(row, version)]},
        "findings_body": {"allOrNone": True, "records": finds} if finds else None,
        "message": message(result, row["Summary__c"]),
    }


def message(result: dict[str, Any], summary: str) -> str:
    """One line for the Deal Desk channel."""
    head = f"{result['deal_id']} contract check {result['run_id']}: {result['outcome']}"
    if result["outcome"] == "PASS":
        return head + ". Ready to Book; Finance books it from the queue."
    flag = " SECURITY FLAG." if result["security_flag"] else ""
    return f"{head}.{flag} {summary} A Deal Desk user must clear it with a reason before Finance can book."


def pipeline_error(req: dict[str, Any], reason: str, run_at: str | None = None) -> dict[str, Any]:
    """After 3 failed tries: a REVIEW check with reason pipeline_error, so Flow 5 parks the deal in Review
    and the version is recorded (the next poll doesn't retry it forever). Upload the File again, or
    delete this check, to run it again."""
    deal_id = req.get("deal_id") or "unknown"
    run_id = f"R{int(req.get('run_no') or 1):03d}"
    summary = f"pipeline_error: {reason}"[:255]
    rec = {"attributes": {"type": "Contract_Check__c"}, "Check_Key__c": f"{deal_id}-{run_id}",
           "Opportunity__r": {"Deal_Id__c": deal_id}, "Outcome__c": "REVIEW", "Failed_Rules__c": "pipeline_error",
           "Rules_Version__c": "", "Run_At__c": run_at or _run_at(), "Security_Flag__c": False,
           "Summary__c": summary, "Contract_Version_Id__c": req.get("content_version_id") or ""}
    return {"schema": SCHEMA, "deal_id": deal_id, "check_key": rec["Check_Key__c"], "outcome": "REVIEW",
            "failed_rules": ["pipeline_error"], "summary": summary, "security_flag": False,
            "check_body": {"allOrNone": True, "records": [rec]}, "findings_body": None,
            "message": f"{deal_id} contract check {run_id}: REVIEW. {summary}. The pipeline gave up after 3 tries; "
                       "a Deal Desk user checks the contract by hand."}


def live_factory(settings: Settings | None = None) -> Callable[[], Provider] | None:
    """The live provider, unless DD_LLM_LIVE=0."""
    s = settings or Settings.load()
    if (s.get("DD_LLM_LIVE", "1") or "1").strip() in ("0", "false", "no"):
        return None
    return lambda: live_provider(DEFAULT_PROVIDER, s)


def ledger(settings: Settings | None = None, path: Path | None = SPEND_LEDGER) -> Ledger:
    s = settings or Settings.load()
    return Ledger(path, s.budget_eur)
