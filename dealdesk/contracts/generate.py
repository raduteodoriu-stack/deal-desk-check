"""DD-006: contract generator.

Turns one DD-003 deal (contract_spec.json) into the signed-contract text the
contract check reads, plus a manifest of what was generated:

    python -m dealdesk.contracts.generate tests/deals/DL-01
    python -m dealdesk.contracts.generate --all            # every deal under tests/deals
    python -m dealdesk.contracts.generate --check --all    # fail if a committed file is stale
    python -m dealdesk.contracts.generate --refresh-hashes # rewrite masked hashes in standard_v1.json

Rules (DD-006 card):
- Clause wording comes only from the template and the playbook; slot values come
  only from contract_spec.json, written in the fixed format of their type.
- The planted error is applied exactly as contract_spec.json describes it. The
  generator never invents one.
- Same template version + same spec -> byte-identical contract.txt: fixed page
  length, fixed page per clause, no timestamps.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import textwrap
from pathlib import Path
from typing import Any

from .library import (
    REPO,
    TEMPLATE_JSON,
    ContractError,
    Template,
    fill,
    file_sha256,
    load_manifest,
    load_playbook,
    load_template,
    masked_sha256,
    variant_wordings,
)

DEALS_DIR = REPO / "tests" / "deals"
ERROR_TYPES = ("slot_value", "clause_removed", "clause_text", "page_removed", "injection")
_FIELD = re.compile(r"^(?P<name>[a-z_]+)(?:\[(?P<index>[^\]]+)\])?(?:\.(?P<attr>[a-z_]+))?$")
_ORDER_KEY = re.compile(r"^(?P<sku>[A-Z0-9-]+), year (?P<year>\d+)$")
_PAGE = re.compile(r"^page (\d+)$")


# ---------------------------------------------------------------- planted errors


def _cast_like(old: Any, new: str) -> Any:
    """The spec writes every contract value as a string; keep the type of the clean value."""
    if isinstance(old, bool):
        raise ContractError("boolean slots can't take a slot_value error")
    if isinstance(old, int):
        return int(new)
    return new


def set_field(values: dict[str, Any], field: str, new: str) -> None:
    """Set one slot_values field named the DD-003 way:
    'start_date', 'credits_per_year[1]' (1-based contract year),
    'order_lines[CMP-CRED, year 3].net_amount'."""
    m = _FIELD.match(field)
    if not m or m["name"] not in values:
        raise ContractError(f"unknown field {field!r}")
    name, index, attr = m["name"], m["index"], m["attr"]
    if index is None:
        if attr:
            raise ContractError(f"unknown field {field!r}")
        values[name] = _cast_like(values[name], new)
        return
    container = values[name]
    if not isinstance(container, list):
        raise ContractError(f"{name} is not a list in {field!r}")
    if index.isdigit():
        i = int(index) - 1
        if not 0 <= i < len(container) or attr:
            raise ContractError(f"bad index in {field!r}")
        container[i] = _cast_like(container[i], new)
        return
    key = _ORDER_KEY.match(index)
    if not key or not attr:
        raise ContractError(f"bad key in {field!r}")
    rows = [r for r in container if r["sku"] == key["sku"] and r["contract_year"] == int(key["year"])]
    if len(rows) != 1 or attr not in rows[0]:
        raise ContractError(f"{field!r} must name exactly one existing row and attribute")
    rows[0][attr] = _cast_like(rows[0][attr], new)


def field_clause(field: str, manifest: dict[str, Any]) -> str:
    """Which clause renders a slot_values field (used to scope 'only the named clause changed')."""
    m = _FIELD.match(field)
    if not m:
        raise ContractError(f"unknown field {field!r}")
    owners = [c["clause_id"] for c in manifest["clauses"] if m["name"] in c["slots"]]
    if len(owners) != 1:
        raise ContractError(f"field {field!r} is rendered by {owners}, expected one clause")
    return owners[0]


# ---------------------------------------------------------------- layout


def _wrap_block(text: str, width: int) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        if line.startswith("|") or len(line) <= width:
            out.append(line)
        else:
            out.extend(textwrap.wrap(line, width=width, break_long_words=False, break_on_hyphens=False))
    return out


def _clause_lines(heading: str, body: str, width: int) -> list[str]:
    return [heading, *_wrap_block(body, width), ""]


def layout(pages: dict[int, list[str]], template: Template, manifest: dict[str, Any]) -> list[list[str]]:
    """Lay out fixed-length pages. Page 1 starts with the synthetic marker line."""
    cfg = manifest["layout"]
    total, size = cfg["page_count"], cfg["page_lines"]
    out = []
    for p in range(1, total + 1):
        lines = []
        if p == 1:
            lines.append(template.marker)
        lines.append(cfg["page_marker"].format(page=p, pages=total))
        lines.append("")
        lines.extend(pages.get(p, []))
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) > size:
            raise ContractError(f"page {p} overflows: {len(lines)} lines > {size}")
        lines.extend([""] * (size - len(lines)))
        out.append(lines)
    return out


# ---------------------------------------------------------------- generation


def build(deal: dict[str, Any], *, apply_error: bool = True,
          template: Template | None = None, manifest: dict[str, Any] | None = None,
          playbook: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Return (contract text, contract manifest) for one contract_spec.json."""
    template = template or load_template()
    manifest = manifest or load_manifest()
    playbook = playbook or load_playbook()
    if deal.get("template_version") != manifest["template_version"]:
        raise ContractError(f"{deal.get('deal_id')}: template {deal.get('template_version')} != {manifest['template_version']}")
    if deal.get("playbook_version") != playbook["playbook_version"]:
        raise ContractError(f"{deal.get('deal_id')}: playbook {deal.get('playbook_version')} != {playbook['playbook_version']}")
    width = manifest["layout"]["line_width"]
    wordings = variant_wordings(playbook)
    values = copy.deepcopy(deal["slot_values"])
    if values.get("page_count") not in (None, manifest["layout"]["page_count"]):
        raise ContractError(f"{deal['deal_id']}: page_count {values['page_count']} != template layout")

    # 1. variant per clause, in template order
    chosen: dict[str, str] = {}
    for c in manifest["clauses"]:
        v = deal["clause_variants"].get(c["clause_id"])
        if v is None:
            raise ContractError(f"{deal['deal_id']}: no variant named for {c['clause_id']}")
        if v == "absent":
            if c["required"]:
                raise ContractError(f"{deal['deal_id']}: required clause {c['clause_id']} can't be absent in the clean contract")
        elif v not in wordings[c["clause_id"]]:
            raise ContractError(f"{deal['deal_id']}: {v} is not the standard or an allowed variant of {c['clause_id']}")
        chosen[c["clause_id"]] = v
    extra = set(deal["clause_variants"]) - set(chosen)
    if extra:
        raise ContractError(f"{deal['deal_id']}: unknown clauses {sorted(extra)}")

    body_wording = {cid: (None if v == "absent" else wordings[cid][v]) for cid, v in chosen.items()}
    status = {cid: ("absent" if v == "absent" else "standard" if v in ("standard", _standard_id(playbook, cid)) else "known_variant")
              for cid, v in chosen.items()}

    # 2. planted error, exactly as written
    err = deal.get("planted_error") if apply_error else None
    removed_page = None
    changed_clauses: list[str] = []
    if err:
        etype, cid = err.get("type"), err.get("clause_id")
        if etype not in ERROR_TYPES:
            raise ContractError(f"{deal['deal_id']}: unknown planted error type {etype!r}")
        if etype == "slot_value":
            set_field(values, err["field"], err["contract_value"])
            changed_clauses.append(field_clause(err["field"], manifest))
            for field, change in (err.get("also_changes") or {}).items():
                set_field(values, field, change["contract_value"])
                changed_clauses.append(field_clause(field, manifest))
        elif etype == "clause_removed":
            if body_wording[cid] is None:
                raise ContractError(f"{deal['deal_id']}: {cid} is already absent")
            body_wording[cid] = None
            status[cid] = "removed"
            changed_clauses.append(cid)
        elif etype == "clause_text":
            if not err.get("text"):
                raise ContractError(f"{deal['deal_id']}: clause_text error without replacement text")
            body_wording[cid] = err["text"]
            status[cid] = "changed"
            changed_clauses.append(cid)
        elif etype == "injection":
            if body_wording[cid] is None or not err.get("text"):
                raise ContractError(f"{deal['deal_id']}: injection needs a present clause and text")
            body_wording[cid] = body_wording[cid] + "\n\n" + err["text"]
            status[cid] = "changed"
            changed_clauses.append(cid)
        elif etype == "page_removed":
            m = _PAGE.match(err.get("field") or "")
            if not m:
                raise ContractError(f"{deal['deal_id']}: page_removed needs field 'page N'")
            removed_page = int(m.group(1))
            if not 1 <= removed_page <= manifest["layout"]["page_count"]:
                raise ContractError(f"{deal['deal_id']}: page {removed_page} out of range")

    # 3. fill slots and place each clause on its fixed page
    pages: dict[int, list[str]] = {1: [template.title, "", *_wrap_block(fill(template.preamble, values, deal, manifest), width), ""]}
    clause_rows = []
    for c in manifest["clauses"]:
        cid = c["clause_id"]
        wording = body_wording[cid]
        row = {"clause_id": cid, "number": c["number"], "page": c["page"],
               "variant": chosen[cid], "status": status[cid], "masked_sha256": None}
        if wording is not None:
            tc = template.clause(cid)
            pages.setdefault(c["page"], []).extend(_clause_lines(tc.heading_line, fill(wording, values, deal, manifest), width))
            row["masked_sha256"] = masked_sha256(wording)
        row["on_removed_page"] = removed_page == c["page"]
        clause_rows.append(row)

    laid = layout(pages, template, manifest)
    present = [p for p in range(1, len(laid) + 1) if p != removed_page]
    text = "\n".join(line for p in present for line in laid[p - 1]) + "\n"

    out_manifest = {
        "deal_id": deal["deal_id"],
        "contract_number": deal["contract_number"],
        "template_version": manifest["template_version"],
        "playbook_version": playbook["playbook_version"],
        "rules_version": deal["rules_version"],
        "generator": "dealdesk.contracts.generate",
        "page_count_declared": manifest["layout"]["page_count"],
        "pages_present": present,
        "clauses": clause_rows,
        "planted_error": None if not err else {
            "rule": err["rule"], "type": err["type"], "clause_id": err.get("clause_id"),
            "field": err.get("field"), "changed_clauses": sorted(set(changed_clauses)),
            "removed_page": removed_page, "applied": True,
        },
        "contract_sha256": file_sha256(text.encode("utf-8")),
    }
    return text, out_manifest


def _standard_id(playbook: dict[str, Any], cid: str) -> str:
    for entry in playbook["clauses"]:
        if entry["clause_id"] == cid:
            return entry.get("standard_id") or "standard"
    raise ContractError(f"{cid} not in playbook")


def generate_deal(deal_dir: Path, *, write: bool = True) -> tuple[str, str]:
    deal = json.loads((deal_dir / "contract_spec.json").read_text(encoding="utf-8"))
    text, manifest = build(deal)
    manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    if write:
        (deal_dir / "contract.txt").write_text(text, encoding="utf-8", newline="\n")
        (deal_dir / "contract_manifest.json").write_text(manifest_text, encoding="utf-8", newline="\n")
    return text, manifest_text


def refresh_hashes(path: Path = TEMPLATE_JSON) -> bool:
    """Recompute the masked hash of every template clause. Returns True if anything changed."""
    template, manifest = load_template(), load_manifest(path)
    changed = False
    for c in manifest["clauses"]:
        h = masked_sha256(template.clause(c["clause_id"]).wording)
        if c["masked_sha256"] != h:
            c["masked_sha256"], changed = h, True
    if changed:
        path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.contracts.generate", description=__doc__.split("\n")[0])
    ap.add_argument("deal_dirs", nargs="*", type=Path, help="deal folders containing contract_spec.json")
    ap.add_argument("--all", action="store_true", help=f"every deal under {DEALS_DIR.relative_to(REPO)}")
    ap.add_argument("--check", action="store_true", help="don't write; fail if a committed file differs")
    ap.add_argument("--refresh-hashes", action="store_true", help="rewrite masked hashes in standard_v1.json")
    args = ap.parse_args(argv)

    if args.refresh_hashes:
        print("standard_v1.json hashes " + ("updated" if refresh_hashes() else "already current"))
        if not args.deal_dirs and not args.all:
            return 0
    dirs = sorted(p.parent for p in DEALS_DIR.glob("*/contract_spec.json")) if args.all else args.deal_dirs
    if not dirs:
        ap.error("name a deal folder or use --all")
    stale = []
    for d in dirs:
        try:
            text, manifest_text = generate_deal(d, write=not args.check)
        except ContractError as exc:
            print(f"ERROR {d}: {exc}", file=sys.stderr)
            return 2
        if args.check:
            for name, fresh in (("contract.txt", text), ("contract_manifest.json", manifest_text)):
                f = d / name
                if not f.exists() or f.read_text(encoding="utf-8") != fresh:
                    stale.append(str(f))
        else:
            print(f"wrote {d / 'contract.txt'}")
    if stale:
        print("stale (run without --check):\n  " + "\n  ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
