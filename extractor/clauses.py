"""DD-007 inputs: one task per clause in DD-014's `llm_queue`, and the prompt for it.

What a task holds (DEC-21 decision 2): the clause text, its approved wordings from the
playbook, DD-014's word diff, and the fields the clause can fill. Fields are derived,
not typed: template slots -> `precheck_v1.json` slot_fields, plus the clause's
wording_fields, plus helper slots for derived fields (opt_out_month). Only fields the
pre-check left `not_found` are asked for, so a pre-check value is never overwritten.

Guards before anything is built:
- a clause in `held_from_llm` (injection screen, C-21) is never turned into a task;
- the injection screen runs again on the clause text; a hit refuses the task.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import load_json, load_manifest, load_playbook, load_template, slots_in, variant_wordings
from dealdesk.precheck.patterns import load_precheck
from dealdesk.precheck.screens import compile_injection, screen_text

from .verify import FIELD_TYPES, HELPER_SLOTS, FieldSpec, field_spec, helper_spec, repair_text, response_shape

REPO = Path(__file__).resolve().parents[1]
PROMPT_FILE = REPO / "prompts" / "extract_v1.md"


class HeldClause(Exception):
    """A clause the injection screen holds back. It is never sent."""


@dataclass
class ClauseTask:
    deal_id: str
    clause_id: str
    heading: str
    page: int | None
    text: str
    diff: list[list[str]]
    approved: dict[str, str]
    fields: list[FieldSpec]
    start_date: str | None = None
    known_names: list[tuple[str, str]] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)   # slots the LLM is not asked for (MVP)


class Catalog:
    """Template, playbook and pre-check config, loaded once."""

    def __init__(self) -> None:
        self.manifest = load_manifest()
        self.playbook = load_playbook()
        self.precheck = load_precheck()
        self.wordings = variant_wordings(self.playbook)
        self.template = {c.clause_id: c for c in load_template().clauses}
        self.injection = compile_injection(self.precheck)

    def clause_fields(self, clause_id: str) -> tuple[list[FieldSpec], list[str]]:
        """Every field this clause can fill, and the slots the LLM isn't asked for."""
        specs: list[FieldSpec] = []
        unsupported: list[str] = []
        seen: set[str] = set()
        slot_fields = self.precheck["slot_fields"]
        for slot in slots_in(self.template[clause_id].wording):
            path = slot_fields.get(slot)
            if path in FIELD_TYPES and path not in seen:
                specs.append(field_spec(path))
                seen.add(path)
            elif slot in HELPER_SLOTS and slot not in seen:
                specs.append(helper_spec(slot))
                seen.add(slot)
            elif path is None and slot not in HELPER_SLOTS:
                unsupported.append(slot)
        for wording in self.precheck["wording_fields"].get(clause_id, {}).values():
            for path in wording:
                if path in FIELD_TYPES and path not in seen:
                    specs.append(field_spec(path))
                    seen.add(path)
        return specs, unsupported


def _status(extraction: dict[str, Any], path: str) -> str:
    group, name = path.split(".", 1)
    return extraction[group][name]["status"]


def load_tasks(deal_dir: Path, catalog: Catalog | None = None) -> tuple[list[ClauseTask], list[dict[str, Any]]]:
    """Tasks for every queued clause in a deal folder, plus any clause the guards refused."""
    return tasks_from(load_json(deal_dir / "precheck_report.json"),
                      load_json(deal_dir / "precheck_extraction.json"),
                      load_json(deal_dir / "account.json"), catalog)


def tasks_from(report: dict[str, Any], extraction: dict[str, Any], account: dict[str, Any],
               catalog: Catalog | None = None) -> tuple[list[ClauseTask], list[dict[str, Any]]]:
    catalog = catalog or Catalog()
    held = {h["clause_id"] for h in report.get("held_from_llm", [])}
    clauses = {c["id"]: c for c in report["clauses"]}
    names = _known_names(account, clauses.get("CL-SIG-01"))
    start = extraction["term"]["start_date"]
    tasks, refused = [], []
    for cid in report["llm_queue"]:
        c = clauses[cid]
        if cid in held:
            refused.append({"rule": "C-21", "type": "held_from_llm", "clause_id": cid})
            continue
        if screen_text(c["text"], catalog.injection):
            refused.append({"rule": "C-21", "type": "injection_screen_hit", "security_flag": True, "clause_id": cid})
            continue
        specs, unsupported = catalog.clause_fields(cid)
        if c["status"] == "standard" and c.get("unparsed_slots"):
            wanted = {catalog.precheck["slot_fields"].get(s) for s in c["unparsed_slots"]}
            specs = [s for s in specs if s.path in wanted]
        specs = [s for s in specs if _status(extraction, s.path) == "not_found"]
        tasks.append(ClauseTask(
            deal_id=report["deal_id"], clause_id=cid, heading=catalog.template[cid].heading,
            page=c.get("page"), text=c["text"], diff=c.get("diff", []),
            approved=catalog.wordings.get(cid, {}), fields=specs,
            start_date=start["value"] if start["status"] == "found" else None,
            known_names=names, unsupported=unsupported))
    return tasks, refused


def _known_names(account: dict[str, Any], sig: dict[str, Any] | None) -> list[tuple[str, str]]:
    names = [(account.get("legal_name"), "CUSTOMER"), (account.get("vat_id"), "CUSTOMER_VAT")]
    contact = account.get("billing_contact") or {}
    names += [(contact.get("name"), "PERSON"), (contact.get("email"), "EMAIL")]
    if sig:
        for slot in ("customer_signatory_name", "vendor_signatory_name"):
            s = sig.get("slots", {}).get(slot)
            if s and s.get("value"):
                names.append((s["value"], "PERSON"))
    return [(real, label) for real, label in names if real]


# ---------------------------------------------------------------- prompt


def prompt_blocks(path: Path = PROMPT_FILE) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## System\n(.*?)^## User\n(.*)\Z", text, re.S | re.M)
    if not m:
        raise ValueError(f"{path.name}: needs '## System' and '## User' blocks")
    return m.group(1).strip(), m.group(2).strip()


def _fill(template: str, values: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        return values[m.group(1)] if m.group(1) in values else m.group(0)
    return re.sub(r"\{\{([a-z_]+)\}\}", sub, template)


def build_messages(task: ClauseTask, path: Path = PROMPT_FILE) -> list[dict[str, str]]:
    system, user = prompt_blocks(path)
    approved = "\n".join(f"- {vid}: {w}" for vid, w in task.approved.items()) or "- (none: optional clause)"
    diff = "\n".join(f"{op} {words}" for op, words in task.diff) or "(no diff)"
    specs = "\n".join(f"- {f.name}: {json.dumps(f.schema)}. {f.help}" for f in task.fields) or "- (none)"
    values = {"clause_id": task.clause_id, "heading": task.heading, "page": str(task.page),
              "approved_wordings": approved, "diff": diff, "clause_text": task.text,
              "field_specs": specs, "response_shape": response_shape(task.fields)}
    return [{"role": "system", "content": system}, {"role": "user", "content": _fill(user, values)}]


def repair_message(errors: list[str]) -> str:
    return ("Your JSON did not pass validation. Fix these problems and answer again with the "
            "whole JSON object only:\n" + repair_text(errors))
