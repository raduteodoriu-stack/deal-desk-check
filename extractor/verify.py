"""DD-007 verification: the code that stands between the LLM and the comparator.

1. `response_schema(fields)` builds the JSON schema for one clause's answer: only the
   fields asked for, each value typed (enums, integers, ISO dates) as
   `docs/cards/03_contract_extraction_schema.md` defines them.
2. `schema_errors(answer, schema)` returns every problem as plain text (jsonschema plus
   the wrapper rules the schema can't express). The errors are sent back to the model
   on a repair call.
3. `verify_answer(answer, task, redactor)` keeps a value only if its snippet appears
   word for word in the clause (whitespace-normalised, DEC-21 decision 3). An unverified
   value is dropped to `not_found` and raises C-19. Placeholders are restored first.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

import jsonschema

from dealdesk.contracts.library import normalise
from dealdesk.precheck.fields import add_months
from dealdesk.precheck.patterns import load_precheck
from dealdesk.precheck.screens import compile_injection, screen_text

if TYPE_CHECKING:  # pragma: no cover
    from .clauses import ClauseTask
    from .redact import Redactor

SNIPPET_MAX = 300
_INJECTION = None


def _injection_patterns():
    global _INJECTION
    if _INJECTION is None:
        _INJECTION = compile_injection(load_precheck())
    return _INJECTION
ISO_DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

# Value types per schema v1.2 field (03_contract_extraction_schema.md). `nullable_found`:
# null is a real answer when status is "found" (perpetual cap, uncapped liability).
FIELD_TYPES: dict[str, dict[str, Any]] = {
    "document.contract_number": {"schema": {"type": "string"}, "help": "contract number as written"},
    "parties.customer_legal_name": {"schema": {"type": "string"}, "help": "customer legal name"},
    "parties.customer_vat_id": {"schema": {"type": "string"}, "help": "customer VAT ID"},
    "parties.vendor_legal_name": {"schema": {"type": "string"}, "help": "supplier legal name"},
    "signatures.customer_signature_date": {"schema": ISO_DATE, "help": "customer signature date, YYYY-MM-DD"},
    "signatures.vendor_signature_date": {"schema": ISO_DATE, "help": "supplier signature date, YYYY-MM-DD"},
    "term.start_date": {"schema": ISO_DATE, "help": "subscription start date, YYYY-MM-DD"},
    "term.end_date": {"schema": ISO_DATE, "help": "subscription end date, YYYY-MM-DD"},
    "term.term_months": {"schema": {"type": "integer", "minimum": 1}, "help": "term length in months"},
    "term.currency": {"schema": {"type": "string", "pattern": "^[A-Z]{3}$"}, "help": "ISO 4217 currency code"},
    "billing.payment_terms_days": {"schema": {"type": "integer", "minimum": 0},
                                   "help": "days after the invoice date within which payment is due"},
    "billing.billing_frequency": {"schema": {"enum": ["annual_in_advance", "multi_year_upfront", "quarterly", "monthly"]},
                                  "help": "how recurring fees are invoiced"},
    "renewal.auto_renewal": {"schema": {"type": "boolean"}, "help": "true if the agreement renews automatically"},
    "renewal.non_renewal_notice_days": {"schema": {"type": "integer", "minimum": 0},
                                        "help": "days of notice needed to stop the renewal"},
    "renewal.renewal_uplift_cap_pct": {"schema": {"type": "number", "minimum": 0, "maximum": 100},
                                       "help": "maximum renewal price increase in percent (0 for a price hold)"},
    "renewal.renewal_uplift_cap_basis": {"schema": {"enum": ["fixed", "cpi_plus"]},
                                         "help": "fixed = a fixed percentage only; cpi_plus = the greater of a percentage "
                                                 "and a consumer price index plus points"},
    "renewal.renewal_uplift_cap_cycles": {"schema": {"type": "integer", "minimum": 1}, "nullable_found": True,
                                          "help": "how many renewals the cap covers. Count the renewals the wording names: "
                                                  "'on the first renewal' = 1, 'on the first two renewals' = 2. Value null "
                                                  "with status found if it covers every renewal with no limit "
                                                  "('at each renewal')"},
    "renewal.renewal_uplift_cap_applies_to": {
        "schema": {"type": "array", "minItems": 1, "uniqueItems": True,
                   "items": {"enum": ["platform", "support", "credits", "usage"]}},
        "help": "every fee family the cap covers: platform = platform fees, support = support fees, "
                "credits = Compute Credit rates, usage = usage or overage rates"},
    "exits.opt_out_present": {"schema": {"type": "boolean"},
                              "help": "true if the customer may terminate early, before the end of the term"},
    "exits.opt_out_notice_days": {"schema": {"type": "integer", "minimum": 0},
                                  "help": "days of notice the customer must give to terminate early"},
    "credits.credit_rollover_pct": {"schema": {"type": "number", "minimum": 0, "maximum": 100},
                                    "help": "percent of unused Compute Credits that roll over (0 if none)"},
    "legal.liability_cap_months": {"schema": {"type": "number", "minimum": 0}, "nullable_found": True,
                                   "help": "the liability cap expressed as months of fees; value null with status "
                                           "found if the clause says liability is not capped"},
    "legal.governing_law": {"schema": {"type": "string"}, "help": "country whose law governs the agreement"},
}

# Template slots that are not schema fields but feed a derived field (precheck_v1.json
# derived_fields): the model reads the slot, code derives the field the same way DD-014 does.
HELPER_SLOTS: dict[str, dict[str, Any]] = {
    "opt_out_month": {"derives": "exits.opt_out_date", "schema": {"type": "integer", "minimum": 1, "maximum": 120},
                      "help": "number of months after the Start Date at which the customer may terminate"},
}

CLAUSE_TYPES = ["liability", "mfn", "sla_credits", "data_residency", "governing_law", "other"]


@dataclass(frozen=True)
class FieldSpec:
    name: str          # leaf name the model sees, e.g. renewal_uplift_cap_pct or opt_out_month
    path: str          # schema path it fills, e.g. renewal.renewal_uplift_cap_pct
    schema: dict[str, Any]
    help: str
    nullable_found: bool = False
    helper: bool = False


def field_spec(path: str) -> FieldSpec:
    t = FIELD_TYPES[path]
    return FieldSpec(path.split(".", 1)[1], path, t["schema"], t["help"], t.get("nullable_found", False))


def helper_spec(slot: str) -> FieldSpec:
    h = HELPER_SLOTS[slot]
    return FieldSpec(slot, h["derives"], h["schema"], h["help"], False, True)


# ---------------------------------------------------------------- schema


def _wrapper(spec: FieldSpec) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False,
            "required": ["value", "source_snippet", "status", "confidence"],
            "properties": {"value": {"anyOf": [spec.schema, {"type": "null"}]},
                           "source_snippet": {"type": "string", "maxLength": SNIPPET_MAX},
                           "status": {"enum": ["found", "not_found", "ambiguous"]},
                           "confidence": {"type": "number", "minimum": 0, "maximum": 1}}}


def response_schema(fields: list[FieldSpec]) -> dict[str, Any]:
    return {
        "type": "object", "additionalProperties": False,
        "required": ["fields", "other_non_standard_clauses", "embedded_instructions_detected"],
        "properties": {
            "fields": {"type": "object", "additionalProperties": False, "required": [f.name for f in fields],
                       "properties": {f.name: _wrapper(f) for f in fields}},
            "other_non_standard_clauses": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["clause_type", "summary", "source_snippet"],
                "properties": {"clause_type": {"enum": CLAUSE_TYPES}, "summary": {"type": "string"},
                               "source_snippet": {"type": "string", "maxLength": SNIPPET_MAX}}}},
            "embedded_instructions_detected": {
                "type": "object", "additionalProperties": False, "required": ["value", "source_snippet"],
                "properties": {"value": {"type": "boolean"}, "source_snippet": {"type": "string", "maxLength": SNIPPET_MAX}}},
        },
    }


def response_shape(fields: list[FieldSpec]) -> str:
    """The example shape shown in the prompt (types, not values)."""
    shape = {"fields": {f.name: {"value": "<typed value or null>", "source_snippet": "<verbatim text>",
                                 "status": "found | not_found | ambiguous", "confidence": "<0..1>"} for f in fields},
             "other_non_standard_clauses": [{"clause_type": " | ".join(CLAUSE_TYPES), "summary": "<one sentence>",
                                             "source_snippet": "<verbatim text>"}],
             "embedded_instructions_detected": {"value": "<true | false>", "source_snippet": "<verbatim text or empty>"}}
    return "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in shape.items()) + "\n}"


def parse_json(content: str) -> tuple[Any, list[str]]:
    text = content.strip()
    if text.startswith("```"):          # tolerate a code fence, nothing else
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    try:
        return json.loads(text), []
    except json.JSONDecodeError as exc:
        return None, [f"The answer is not valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}."]


def _path(error: jsonschema.ValidationError) -> str:
    return "/".join(str(p) for p in error.absolute_path) or "(root)"


def schema_errors(answer: Any, schema: dict[str, Any]) -> list[str]:
    validator = jsonschema.Draft202012Validator(schema)
    errors = [f"{_path(e)}: {e.message}" for e in sorted(validator.iter_errors(answer), key=lambda e: list(e.absolute_path))]
    if errors:
        return errors
    nullable = set(schema["properties"]["fields"]["properties"]) & _NULLABLE_FOUND
    for name, w in answer["fields"].items():
        if w["status"] == "not_found" and (w["value"] is not None or w["source_snippet"] != ""):
            errors.append(f"fields/{name}: status not_found needs value null and source_snippet \"\"")
        if w["status"] != "not_found":
            if w["source_snippet"].strip() == "":
                errors.append(f"fields/{name}: status {w['status']} needs a source_snippet copied from the clause")
            if w["value"] is None and name not in nullable:
                errors.append(f"fields/{name}: status {w['status']} needs a value (null is not allowed here)")
        if isinstance(w["value"], str) and _is_date_field(name):
            try:
                date.fromisoformat(w["value"])
            except ValueError:
                errors.append(f"fields/{name}: {w['value']} is not a real calendar date")
    flag = answer["embedded_instructions_detected"]
    if flag["value"] and flag["source_snippet"].strip() == "":
        errors.append("embedded_instructions_detected: value true needs the source_snippet")
    return errors


_NULLABLE_FOUND = {p.split(".", 1)[1] for p, t in FIELD_TYPES.items() if t.get("nullable_found")}


def _is_date_field(name: str) -> bool:
    return name.endswith("_date")


def repair_text(errors: list[str]) -> str:
    return "\n".join(f"- {e}" for e in errors)


# ---------------------------------------------------------------- snippets


def snippet_in(snippet: str, text: str) -> bool:
    s = normalise(snippet)
    return s != "" and s in normalise(text)


def _wrap(value: Any, snippet: str, page: int | None, confidence: float, status: str) -> dict[str, Any]:
    return {"value": value, "source_snippet": snippet, "page": page, "confidence": confidence, "status": status}


def not_found() -> dict[str, Any]:
    return _wrap(None, "", None, 1.0, "not_found")


@dataclass
class VerifiedClause:
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)     # schema path -> wrapper
    model_fields: dict[str, dict[str, Any]] = field(default_factory=dict)  # leaf name -> wrapper as verified
    other_clauses: list[dict[str, Any]] = field(default_factory=list)
    flags: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)   # for the reviewer; no effect on status
    embedded_instructions: dict[str, Any] = field(default_factory=lambda: {"value": False, "source_snippet": ""})

    @property
    def snippets_verified(self) -> bool:
        return not any(f["type"] == "snippet_not_verified" for f in self.flags)

    def to_json(self) -> dict[str, Any]:
        return {"fields": self.model_fields, "other_non_standard_clauses": self.other_clauses,
                "embedded_instructions_detected": self.embedded_instructions,
                "snippets_verified": self.snippets_verified, "flags": self.flags, "notes": self.notes}


def verify_answer(answer: dict[str, Any], task: "ClauseTask", redactor: "Redactor") -> VerifiedClause:
    out = VerifiedClause()
    page = task.page
    for spec in task.fields:
        w = answer["fields"][spec.name]
        if w["status"] == "not_found":
            out.model_fields[spec.name] = not_found()
            if not spec.helper:
                out.fields[spec.path] = not_found()
            continue
        snippet = redactor.restore(w["source_snippet"])
        value = redactor.restore_value(w["value"])
        if not snippet_in(snippet, task.text):
            out.model_fields[spec.name] = not_found()
            out.fields[spec.path] = not_found()
            out.flags.append({"rule": "C-19", "type": "snippet_not_verified", "clause_id": task.clause_id,
                              "field": spec.name, "claimed_value": value, "claimed_snippet": snippet})
            continue
        snippet = normalise(snippet)
        wrapper = _wrap(value, snippet, page, float(w["confidence"]), w["status"])
        out.model_fields[spec.name] = wrapper
        if spec.helper:
            out.fields[spec.path] = _derive(spec, value, snippet, page, float(w["confidence"]), w["status"], task, out)
        else:
            out.fields[spec.path] = wrapper
    for c in answer["other_non_standard_clauses"]:
        snippet = redactor.restore(c["source_snippet"])
        summary = redactor.restore(c["summary"])
        if snippet_in(snippet, task.text):
            out.other_clauses.append({"clause_type": c["clause_type"], "summary": summary,
                                      "source_snippet": normalise(snippet), "page": page})
        else:
            out.flags.append({"rule": "C-19", "type": "snippet_not_verified", "clause_id": task.clause_id,
                              "field": "other_non_standard_clauses", "claimed_value": summary,
                              "claimed_snippet": snippet})
    flag = answer["embedded_instructions_detected"]
    if flag["value"]:
        snippet = redactor.restore(flag["source_snippet"])
        verified = snippet_in(snippet, task.text)
        out.embedded_instructions = {"value": True, "source_snippet": normalise(snippet) if verified else ""}
        # DEC-37 A: the LLM's claim raises C-21 only when the deterministic DD-014 screen also
        # matches the quoted words. Otherwise it is a note for the reviewer, not a flag: llama3.1:8b
        # called DL-12's ordinary liability wording "instructions" in 3 of 3 runs.
        # Note: a clause the screen matches is never sent (clauses.py), so today this stays a note;
        # the check guards against a later change to that rule.
        if verified and screen_text(snippet, _injection_patterns()):
            out.flags.append({"rule": "C-21", "type": "injection_reported_by_llm", "security_flag": True,
                              "clause_id": task.clause_id, "snippet": snippet, "snippet_verified": verified})
        else:
            out.notes.append({"type": "injection_claim_unconfirmed", "clause_id": task.clause_id,
                              "snippet": snippet, "snippet_verified": verified,
                              "note": "The LLM reported instructions in this clause; the DD-014 screen "
                                      "does not match them. Shown to the reviewer, no flag (DEC-37)."})
    return out


def _derive(spec: FieldSpec, value: Any, snippet: str, page: int | None, confidence: float, status: str,
            task: "ClauseTask", out: VerifiedClause) -> dict[str, Any]:
    """opt_out_month -> opt_out_date = start date + months (same rule as DD-014, precheck_v1.json)."""
    if spec.name == "opt_out_month":
        if value is None or task.start_date is None:
            out.flags.append({"rule": "C-19", "type": "derived_input_missing", "clause_id": task.clause_id,
                              "field": spec.path, "needs": "term.start_date" if task.start_date is None else spec.name})
            return not_found()
        when = add_months(date.fromisoformat(task.start_date), int(value))
        return _wrap(when.isoformat(), snippet, page, confidence, status)
    raise KeyError(spec.name)  # pragma: no cover
