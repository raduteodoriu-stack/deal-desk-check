"""DD-006: contract library: template, manifest and playbook loaders, slot formats, hashing.

Everything the generator (and later the DD-014 pre-check) needs to know about the
standard contract comes from three files:

- contracts/template/standard_v1.txt   the standard wording, one heading per clause
- contracts/template/standard_v1.json  clause order, page, slots, slot formats, masked hashes
- contracts/playbook_v1.json           allowed variants, forbidden examples, reviewer notes

No clause wording lives in this code. Slot values are written in one fixed format
per slot type (DEC-19 decision 3), so DD-014 can read them back with fixed anchors.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO / "contracts"
TEMPLATE_TXT = CONTRACTS_DIR / "template" / "standard_v1.txt"
TEMPLATE_JSON = CONTRACTS_DIR / "template" / "standard_v1.json"
PLAYBOOK_JSON = CONTRACTS_DIR / "playbook_v1.json"
PLAYBOOK_MD = CONTRACTS_DIR / "playbook_v1.md"

HEADING = re.compile(r"^(?P<number>\d+(?:\.\d+)?) (?P<heading>.+) \[(?P<clause_id>CL-[A-Z]{3}-\d{2})\]$")
SLOT = re.compile(r"\{\{([a-z0-9_]+)\}\}")
CLAUSE_ID = re.compile(r"\[CL-[A-Z]{3}-\d{2}\]")

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


class ContractError(Exception):
    """The template, playbook or a contract spec can't be used as written."""


# ---------------------------------------------------------------- template text


@dataclass(frozen=True)
class TemplateClause:
    clause_id: str
    number: str
    heading: str
    wording: str  # body with {{slots}}, paragraphs separated by a blank line

    @property
    def heading_line(self) -> str:
        return f"{self.number} {self.heading} [{self.clause_id}]"


@dataclass(frozen=True)
class Template:
    marker: str
    title: str
    preamble: str
    clauses: tuple[TemplateClause, ...]

    def clause(self, clause_id: str) -> TemplateClause:
        for c in self.clauses:
            if c.clause_id == clause_id:
                return c
        raise ContractError(f"clause {clause_id} is not in the template")


def _strip_blank(lines: list[str]) -> list[str]:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def parse_template(text: str) -> Template:
    lines = text.rstrip("\n").split("\n")
    if len(lines) < 3:
        raise ContractError("template too short")
    marker, title = lines[0], lines[1]
    starts = [i for i, line in enumerate(lines) if HEADING.match(line)]
    if not starts:
        raise ContractError("template has no clause headings")
    preamble = "\n".join(_strip_blank(lines[2:starts[0]]))
    clauses = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        m = HEADING.match(lines[start])
        body = "\n".join(_strip_blank(lines[start + 1:end]))
        if CLAUSE_ID.search(body):
            raise ContractError(f"clause ID inside the body of {m['clause_id']}")
        clauses.append(TemplateClause(m["clause_id"], m["number"], m["heading"], body))
    return Template(marker, title, preamble, tuple(clauses))


def load_template(path: Path = TEMPLATE_TXT) -> Template:
    return parse_template(path.read_text(encoding="utf-8"))


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"can't read {path}: {exc}") from exc


def load_manifest(path: Path = TEMPLATE_JSON) -> dict[str, Any]:
    return load_json(path)


def load_playbook(path: Path = PLAYBOOK_JSON) -> dict[str, Any]:
    return load_json(path)


def slots_in(wording: str) -> list[str]:
    seen: list[str] = []
    for name in SLOT.findall(wording):
        if name not in seen:
            seen.append(name)
    return seen


# ---------------------------------------------------------------- hashing


def normalise(text: str) -> str:
    """Whitespace-normalised text: every run of whitespace becomes one space."""
    return " ".join(text.split())


def masked_sha256(wording: str) -> str:
    """Fingerprint of a clause body with slots masked as {{name}} (heading excluded)."""
    return "sha256:" + hashlib.sha256(normalise(wording).encode("utf-8")).hexdigest()


def file_sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- variants


def variant_wordings(playbook: dict[str, Any]) -> dict[str, dict[str, str]]:
    """{clause_id: {variant_id: wording}}. The standard is listed under 'standard'
    and, where the playbook names it differently (CL-LAW-01.es), under that id too."""
    out: dict[str, dict[str, str]] = {}
    for entry in playbook["clauses"]:
        cid = entry["clause_id"]
        wordings: dict[str, str] = {}
        if entry["standard"] is not None:
            wordings["standard"] = entry["standard"]
            if entry.get("standard_id") and entry["standard_id"] != "standard":
                wordings[entry["standard_id"]] = entry["standard"]
        for v in entry["allowed_variants"]:
            wordings[v["id"]] = v["wording"]
        out[cid] = wordings
    return out


# ---------------------------------------------------------------- slot formats


def fmt_date(value: str) -> str:
    d = date.fromisoformat(value)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_int(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        raise ContractError(f"not an integer: {value!r}")
    return f"{int(value):,}"


def fmt_money(value: Any) -> str:
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    return f"€{amount:,.2f}"


def fmt_percent(value: Any) -> str:
    d = Decimal(str(value))
    text = format(d.normalize(), "f")
    return text


def fmt_schedule(values: list[Any]) -> str:
    if not values:
        raise ContractError("empty per-year schedule")
    return "; ".join(f"Contract Year {i}: {fmt_int(v)}" for i, v in enumerate(values, start=1))


def fmt_order_table(lines: list[dict[str, Any]], header: str) -> str:
    rows = [header]
    for line in sorted(lines, key=lambda x: x["line_no"]):
        cells = [
            str(line["line_no"]),
            line["sku"],
            line["description"],
            str(line["contract_year"]),
            fmt_int(line["quantity"]),
            fmt_money(line["net_amount"]),
            str(line.get("free_months", 0)),
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def format_slot(name: str, value: Any, manifest: dict[str, Any]) -> str:
    """Write one slot value in the single fixed format of its type."""
    spec = manifest["slots"].get(name)
    if spec is None:
        raise ContractError(f"slot {name} is not declared in the template manifest")
    if value is None:
        raise ContractError(f"slot {name} has no value")
    kind = spec["type"]
    if kind == "date":
        return fmt_date(value)
    if kind == "money":
        return fmt_money(value)
    if kind == "integer":
        return fmt_int(value)
    if kind == "percent":
        return fmt_percent(value)
    if kind in ("text", "code", "currency"):
        return str(value)
    if kind == "billing_frequency":
        phrases = manifest["slot_types"]["billing_frequency"]["values"]
        if value not in phrases:
            raise ContractError(f"billing frequency {value!r} has no fixed phrase")
        return phrases[value]
    if kind == "credit_schedule":
        return fmt_schedule(value)
    if kind == "order_table":
        return fmt_order_table(value, manifest["slot_types"]["order_table"]["header"])
    raise ContractError(f"unknown slot type {kind!r} for {name}")


def slot_value(name: str, values: dict[str, Any], deal: dict[str, Any], manifest: dict[str, Any]) -> Any:
    """Look a slot up by the source path the manifest gives it (dotted, from slot_values;
    'spec.<key>' reads the top level of contract_spec.json)."""
    source = manifest["slots"][name]["source"]
    if source.startswith("spec."):
        node: Any = deal
        parts = source[len("spec."):].split(".")
    else:
        node = values
        parts = source.split(".")
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            raise ContractError(f"slot {name}: source {source} not found")
        node = node[part]
    return node


def fill(wording: str, values: dict[str, Any], deal: dict[str, Any], manifest: dict[str, Any]) -> str:
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        return format_slot(name, slot_value(name, values, deal, manifest), manifest)

    return SLOT.sub(repl, wording)
