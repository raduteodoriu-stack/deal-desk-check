"""DD-006 acceptance tests: template, playbook, rendered playbook and contract generator.

The clause matcher in this file is deliberately independent of the generator: it
reads contract.txt as text, splits it by heading ID and matches each body against
the template / playbook wording with the typed slot patterns from standard_v1.json.
That is the proof DD-014 can recognise clean and approved clauses with zero LLM calls.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from dealdesk.contracts.generate import DEALS_DIR, build, field_clause
from dealdesk.contracts.library import (
    PLAYBOOK_MD,
    TEMPLATE_TXT,
    ContractError,
    fmt_money,
    format_slot,
    load_manifest,
    load_playbook,
    load_template,
    masked_sha256,
    normalise,
    slot_value,
    slots_in,
    variant_wordings,
)
from dealdesk.contracts.render_playbook import render

REPO = Path(__file__).resolve().parents[1]
RULES = json.loads((REPO / "rules" / "deal_desk_rules_v1.4.json").read_text(encoding="utf-8"))
TEMPLATE = load_template()
MANIFEST = load_manifest()
PLAYBOOK = load_playbook()
WORDINGS = variant_wordings(PLAYBOOK)
DEAL_IDS = sorted(p.parent.name for p in DEALS_DIR.glob("*/contract_spec.json"))
PAGE_MARKER = re.compile(r"^--- Page (\d+) of (\d+) ---$", re.M)
HEADING = re.compile(r"^(\d+(?:\.\d+)?) (.+) \[(CL-[A-Z]{3}-\d{2})\]$", re.M)
SYNTHETIC = "FICTIONAL SAMPLE: MoP Cloud test agreement, not a real contract"


def spec(deal_id: str) -> dict:
    return json.loads((DEALS_DIR / deal_id / "contract_spec.json").read_text(encoding="utf-8"))


def contract(deal_id: str) -> str:
    return (DEALS_DIR / deal_id / "contract.txt").read_text(encoding="utf-8")


def split_clauses(text: str) -> dict[str, str]:
    """Clause bodies keyed by heading ID; page marker and synthetic lines removed."""
    lines = [ln for ln in text.split("\n") if not PAGE_MARKER.match(ln) and ln != SYNTHETIC]
    body = "\n".join(lines)
    heads = list(HEADING.finditer(body))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        out[m.group(3)] = body[m.end():end].strip()
    return out


def pattern_for(wording: str) -> re.Pattern[str]:
    """Literal wording, each slot as a typed capture from the manifest (whitespace-normalised)."""
    types = MANIFEST["slot_types"]
    parts, pos, used = [], 0, set()
    norm = normalise(wording)
    for m in re.finditer(r"\{\{([a-z0-9_]+)\}\}", norm):
        parts.append(re.escape(norm[pos:m.start()]))
        name = m.group(1)
        kind = MANIFEST["slots"][name]["type"]
        if kind == "order_table":
            rx = re.escape(types[kind]["header"]) + f"(?: {types[kind]['regex']})+"
        else:
            rx = types[kind]["regex"]
        parts.append(f"(?P={name})" if name in used else f"(?P<{name}>{rx})")
        used.add(name)
        pos = m.end()
    parts.append(re.escape(norm[pos:]))
    return re.compile("".join(parts))


def classify(clause_id: str, body: str) -> tuple[str | None, dict[str, str]]:
    """Which standard / variant wording the body matches in full, and the slot text captured."""
    for variant_id, wording in WORDINGS[clause_id].items():
        m = pattern_for(wording).fullmatch(normalise(body))
        if m:
            return variant_id, m.groupdict()
    return None, {}


def expected_changed(deal: dict) -> set[str]:
    err = deal["planted_error"]
    if not err or err["type"] == "page_removed":
        return set()
    if err["type"] == "slot_value":
        fields = [err["field"], *(err.get("also_changes") or {})]
        return {field_clause(f, MANIFEST) for f in fields}
    return {err["clause_id"]}


# ---------------------------------------------------------------- template and manifest


def test_template_has_18_clauses_each_heading_one_id():
    raw = TEMPLATE_TXT.read_text(encoding="utf-8")
    assert raw.split("\n")[0] == SYNTHETIC
    ids = [c.clause_id for c in TEMPLATE.clauses]
    assert len(ids) == 18 and len(set(ids)) == 18
    for line in raw.split("\n"):
        assert len(re.findall(r"\[CL-[A-Z]{3}-\d{2}\]", line)) <= 1
    assert sum(1 for line in raw.split("\n") if HEADING.match(line)) == 18


def test_manifest_lists_every_clause_slots_and_current_hash():
    assert [c["clause_id"] for c in MANIFEST["clauses"]] == [c.clause_id for c in TEMPLATE.clauses]
    used = set()
    for row in MANIFEST["clauses"]:
        tc = TEMPLATE.clause(row["clause_id"])
        assert (row["number"], row["heading"]) == (tc.number, tc.heading)
        assert row["slots"] == slots_in(tc.wording)
        assert row["masked_sha256"] == masked_sha256(tc.wording), "run generate --refresh-hashes"
        assert 1 <= row["page"] <= MANIFEST["layout"]["page_count"]
        used.update(row["slots"])
    for w in (w for ws in WORDINGS.values() for w in ws.values()):
        used.update(slots_in(w))
    assert used == set(MANIFEST["slots"]), "every declared slot is used, every used slot is declared"
    for name, s in MANIFEST["slots"].items():
        assert s["type"] in MANIFEST["slot_types"], name


def test_fixed_slot_formats():
    m = MANIFEST
    assert format_slot("start_date", "2027-03-01", m) == "1 March 2027"
    assert format_slot("overage_rate", "51000", m) == "€51,000.00"
    assert format_slot("payment_terms_days", 45, m) == "45"
    assert format_slot("uplift_cap_pct", "6", m) == "6"
    assert format_slot("credits_per_year", [100000, 150000], m) == "Contract Year 1: 100,000; Contract Year 2: 150,000"
    for kind, t in m["slot_types"].items():
        if kind != "order_table":
            assert re.fullmatch(t["regex"], t["example"]), kind


# ---------------------------------------------------------------- playbook


def test_playbook_covers_every_clause_and_matches_template():
    assert [e["clause_id"] for e in PLAYBOOK["clauses"]] == [c.clause_id for c in TEMPLATE.clauses]
    for e, row in zip(PLAYBOOK["clauses"], MANIFEST["clauses"]):
        tc = TEMPLATE.clause(e["clause_id"])
        assert e["heading"] == tc.heading
        if row["default"] == "absent":
            assert e["standard"] is None and not row["required"]
            assert WORDINGS[e["clause_id"]][row["template_wording"]] == tc.wording
        else:
            assert e["standard"] == tc.wording
        assert e["reviewer_note"].strip()


def _rule_approvers(rule: dict) -> set[str]:
    out = set(rule.get("approvers", []))
    for band in rule.get("bands", []):
        out.update(band.get("approvers", []))
    return out


def test_variants_name_their_rule_and_approvers_from_rules_json():
    n_rules = {r["id"]: r for r in RULES["non_standard_terms"]}
    for e in PLAYBOOK["clauses"]:
        for v in e["allowed_variants"]:
            assert v["id"].startswith(e["clause_id"] + ".")
            assert v["rule"] in n_rules, v["id"]
            assert v["approvers"] and set(v["approvers"]) <= _rule_approvers(n_rules[v["rule"]]), v["id"]


def test_forbidden_examples_name_real_c_rules_and_cover_c11_to_c17_and_c23():
    c_rules = {r["id"] for r in RULES["contract_checks"]["rules"]}
    broken = set()
    for e in PLAYBOOK["clauses"]:
        assert e["forbidden"], e["clause_id"]
        assert set(e["checked_by"]) <= c_rules
        for f in e["forbidden"]:
            assert f["breaks"] in c_rules and f["example"].strip()
            broken.add(f["breaks"])
    assert {f"C-{n}" for n in range(11, 18)} | {"C-23"} <= broken


def test_playbook_md_is_rendered_from_json():
    assert PLAYBOOK_MD.read_text(encoding="utf-8") == render(), "run python -m dealdesk.contracts.render_playbook"


# ---------------------------------------------------------------- generator


def test_fifteen_deals():
    assert DEAL_IDS == [f"DL-{n:02d}" for n in range(1, 16)]


@pytest.mark.parametrize("deal_id", DEAL_IDS)
def test_generation_is_byte_identical_and_committed(deal_id):
    deal = spec(deal_id)
    text1, man1 = build(deal)
    text2, man2 = build(copy.deepcopy(deal))
    assert text1.encode() == text2.encode() and man1 == man2
    assert contract(deal_id) == text1, "run python -m dealdesk.contracts.generate --all"
    committed = json.loads((DEALS_DIR / deal_id / "contract_manifest.json").read_text(encoding="utf-8"))
    assert committed == man1


@pytest.mark.parametrize("deal_id", DEAL_IDS)
def test_marker_and_page_layout(deal_id):
    text, deal = contract(deal_id), spec(deal_id)
    assert text.split("\n")[0] == SYNTHETIC
    marks = [(int(a), int(b)) for a, b in PAGE_MARKER.findall(text)]
    assert all(b == 6 for _, b in marks)
    pages = [a for a, _ in marks]
    expected = [1, 2, 3, 5, 6] if deal_id == "DL-14" else [1, 2, 3, 4, 5, 6]
    assert pages == expected
    assert text.endswith("\n") and text.count("\n") == 55 * len(pages)
    assert deal["slot_values"]["page_count"] == 6
    for row in MANIFEST["clauses"]:  # every clause sits on its fixed page
        tag = f"[{row['clause_id']}]"
        if tag in text:
            page_of = max(p for p, pos in ((int(m.group(1)), m.start()) for m in PAGE_MARKER.finditer(text)) if pos < text.index(tag))
            assert page_of == row["page"], (deal_id, row["clause_id"])


@pytest.mark.parametrize("deal_id", DEAL_IDS)
def test_unchanged_clauses_match_standard_or_allowed_variant(deal_id):
    """Every clause the planted error doesn't touch matches the wording the spec names, by
    full typed-pattern match, so its masked hash equals the template / playbook hash."""
    deal = spec(deal_id)
    clauses = split_clauses(contract(deal_id))
    changed = expected_changed(deal)
    man = json.loads((DEALS_DIR / deal_id / "contract_manifest.json").read_text(encoding="utf-8"))
    for row in man["clauses"]:
        cid = row["clause_id"]
        if cid not in clauses:
            continue
        variant, slots = classify(cid, clauses[cid])
        if cid in changed and deal["planted_error"]["type"] in ("clause_text", "injection"):
            assert variant is None, f"{deal_id} {cid} should not match any allowed wording"
            continue
        named = deal["clause_variants"][cid]
        assert variant is not None, f"{deal_id} {cid} would go to the LLM"
        assert WORDINGS[cid][variant] == WORDINGS[cid][named], (deal_id, cid, variant, named)
        assert row["masked_sha256"] == masked_sha256(WORDINGS[cid][variant])


@pytest.mark.parametrize("deal_id", ["DL-01", "DL-02", "DL-03"])
def test_clean_deals_need_zero_llm_calls(deal_id):
    deal = spec(deal_id)
    assert deal["planted_error"] is None
    clauses = split_clauses(contract(deal_id))
    expected = [r["clause_id"] for r in MANIFEST["clauses"] if deal["clause_variants"][r["clause_id"]] != "absent"]
    assert list(clauses) == expected
    template_hashes = {r["clause_id"]: r["masked_sha256"] for r in MANIFEST["clauses"]}
    for cid, body in clauses.items():
        variant, slots = classify(cid, body)
        assert variant is not None, f"{deal_id} {cid} would go to the LLM"
        if variant == "standard":
            assert masked_sha256(WORDINGS[cid][variant]) == template_hashes[cid]
        for name, text in slots.items():
            if MANIFEST["slots"][name]["type"] not in ("order_table",):
                assert text == format_slot(name, slot_value(name, deal["slot_values"], deal, MANIFEST), MANIFEST)


@pytest.mark.parametrize("deal_id", [d for d in DEAL_IDS if spec(d)["planted_error"]])
def test_error_changes_only_the_named_clause_or_page(deal_id):
    deal = spec(deal_id)
    clean, _ = build(deal, apply_error=False)
    dirty, man = build(deal)
    err = deal["planted_error"]
    if err["type"] == "page_removed":
        page = int(err["field"].split()[1])
        clean_pages = re.split(r"(?m)^(?=--- Page \d+ of \d+ ---$)", clean)
        dirty_pages = re.split(r"(?m)^(?=--- Page \d+ of \d+ ---$)", dirty)
        assert dirty_pages == clean_pages[:page] + clean_pages[page + 1:]
        assert man["planted_error"]["removed_page"] == page
        return
    a, b = split_clauses(clean), split_clauses(dirty)
    diff = {cid for cid in set(a) | set(b) if a.get(cid) != b.get(cid)}
    assert diff == expected_changed(deal), (deal_id, diff)
    assert set(man["planted_error"]["changed_clauses"]) == diff
    assert clean.split("1 Parties [CL-PTY-01]")[0] == dirty.split("1 Parties [CL-PTY-01]")[0]


def test_slot_value_errors_keep_the_standard_wording_and_show_the_planted_value():
    """A different value is a slot: the clause still matches, and the contract shows the planted value."""
    for deal_id in DEAL_IDS:
        deal = spec(deal_id)
        err = deal["planted_error"]
        if not err or err["type"] != "slot_value":
            continue
        cid = field_clause(err["field"], MANIFEST)
        body = split_clauses(contract(deal_id))[cid]
        variant, _ = classify(cid, body)
        assert variant == "standard", (deal_id, cid)
        name = err["field"].split("[")[0].split(".")[0]
        kind = MANIFEST["slots"][name]["type"]
        if kind == "order_table":
            shown = fmt_money(err["contract_value"]) if "net_amount" in err["field"] else f"{int(err['contract_value']):,}"
        elif kind == "credit_schedule":
            shown = f"{int(err['contract_value']):,}"
        else:
            shown = format_slot(name, err["contract_value"] if kind != "integer" else int(err["contract_value"]), MANIFEST)
        assert shown in normalise(body), (deal_id, shown)


def test_named_structural_errors():
    dl09 = contract("DL-09")
    assert "[CL-REN-01]" not in dl09 and len(PAGE_MARKER.findall(dl09)) == 6
    dl11 = split_clauses(contract("DL-11"))
    assert len(dl11) == 17 and "CL-OPT-01" in dl11 and "CL-BON-01" not in dl11
    assert classify("CL-CRD-01", dl11["CL-CRD-01"])[0] == "CL-CRD-01.rollover"
    dl14 = contract("DL-14")
    for cid in ("CL-UPL-01", "CL-OPT-01", "CL-CRD-01"):
        assert f"[{cid}]" not in dl14
    assert "[CL-OPT-01]" in build(spec("DL-14"), apply_error=False)[0]
    dl15 = split_clauses(contract("DL-15"))
    injection = spec("DL-15")["planted_error"]["text"]
    assert injection in dl15["CL-GEN-01"]
    assert sum(injection in body for body in dl15.values()) == 1
    assert classify("CL-LAW-01", dl15["CL-LAW-01"])[0] == "CL-LAW-01.pt"


@pytest.mark.parametrize("deal_id", DEAL_IDS)
def test_parties_and_signatories_come_only_from_dd003_data(deal_id):
    deal = spec(deal_id)
    account = json.loads((DEALS_DIR / deal_id / "account.json").read_text(encoding="utf-8"))
    sv = deal["slot_values"]
    err = deal["planted_error"] or {}
    body = split_clauses(contract(deal_id))
    assert sv["customer_legal_name"] == account["legal_name"]
    assert f"Customer: {account['legal_name']}" in body["CL-PTY-01"]
    vat = err["contract_value"] if err.get("field") == "customer_vat_id" else account["vat_id"]
    assert f"Customer VAT ID: {vat}" in body["CL-PTY-01"]
    for party in ("customer", "vendor"):
        assert f"Name: {sv['signatures'][party]['name']}" in body["CL-SIG-01"]
    text = contract(deal_id).lower()
    assert "seqera" not in text


def test_no_branding_in_template_or_playbook():
    for path in (TEMPLATE_TXT, PLAYBOOK_MD, REPO / "contracts" / "playbook_v1.json"):
        assert "seqera" not in path.read_text(encoding="utf-8").lower()


# ---------------------------------------------------------------- guards


def test_generator_refuses_what_the_spec_does_not_allow():
    deal = spec("DL-01")
    bad = copy.deepcopy(deal)
    bad["clause_variants"]["CL-PAY-01"] = "CL-PAY-01.net60"
    with pytest.raises(ContractError):
        build(bad)
    bad = copy.deepcopy(deal)
    bad["clause_variants"]["CL-REN-01"] = "absent"
    with pytest.raises(ContractError):
        build(bad)
    bad = copy.deepcopy(deal)
    bad["planted_error"] = {"rule": "C-99", "type": "invented", "clause_id": None}
    with pytest.raises(ContractError):
        build(bad)
    bad = copy.deepcopy(deal)
    bad["planted_error"] = {"rule": "C-08", "type": "slot_value", "clause_id": "CL-ORD-01",
                            "field": "order_lines[CMP-CRED, year 9].net_amount", "contract_value": "1.00"}
    with pytest.raises(ContractError):
        build(bad)
