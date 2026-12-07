"""DD-005 C: turn the rules JSON into Custom Metadata records (Deal_Desk_Rule__mdt), DEC-23 decision 5.

The rules JSON stays the only source of every threshold (project rule "JSON wins"). This script
writes one .md-meta.xml file per threshold or band into the Salesforce source tree; the Flows and
validation rules read those records, never a number typed into Setup.

Each record is a generic band: Lower__c (with Lower_Inclusive__c), Upper__c (inclusive), a
Number_Value__c or Text_Value__c, the Approvers__c (semicolon list, same role names as the JSON) and
Allowed__c (false = the term is not allowed at all). Every record carries Rule_Id__c and
Rules_Version__c, so the deployed org shows which rules version it runs.

    python tools/sf/rules_to_cmdt.py                       # writes salesforce/force-app/.../customMetadata/
    python tools/sf/rules_to_cmdt.py --check               # exit 1 if the committed files are stale
    python tools/sf/rules_to_cmdt.py --rules rules/deal_desk_rules_v1.7.json --out <dir>

Thresholds are read through dealdesk.rules (the DD-004 loader), so Salesforce and the offline
engine parse the same JSON the same way.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dealdesk.rules import Rules, load_rules  # noqa: E402

DEFAULT_RULES = ROOT / "rules" / "deal_desk_rules_v1.7.json"
DEFAULT_OUT = ROOT / "salesforce" / "force-app" / "main" / "default" / "customMetadata"
TYPE_NAME = "Deal_Desk_Rule"
FIELDS = ("Rule_Id__c", "Rules_Version__c", "Description__c", "Lower__c", "Lower_Inclusive__c", "Upper__c",
          "Number_Value__c", "Text_Value__c", "Date_Value__c", "Approvers__c", "Allowed__c")


@dataclass
class Rec:
    name: str                      # DeveloperName, e.g. A_02
    rule_id: str
    description: str
    lower: Optional[Decimal] = None
    lower_inclusive: bool = False
    upper: Optional[Decimal] = None
    number: Optional[Decimal] = None
    text: Optional[str] = None
    date: Optional[str] = None     # ISO date, e.g. 2027-12-06
    approvers: list = field(default_factory=list)
    allowed: bool = True

    @property
    def label(self) -> str:
        # Custom Metadata labels are limited to 40 characters
        return f"{self.rule_id} {self.description}"[:40]


def _d(x) -> Optional[Decimal]:
    return None if x is None else Decimal(str(x))


def build_records(rules: Rules) -> list[Rec]:
    st = rules.standard
    n = rules.n_rules
    recs: list[Rec] = []

    # ---- A-rules: deal size, Deal Desk, validity, targets
    for rid in ("A-02", "A-03"):
        recs.append(Rec(rid.replace("-", "_"), rid, "TCV threshold", lower=rules.tcv_threshold(rid),
                        lower_inclusive=True, approvers=rules.a_approvers(rid)))
    recs.append(Rec("A_04", "A-04", "Deal Desk on any N-rule or A-02/A-03", approvers=rules.a_approvers("A-04")))
    recs.append(Rec("A_07", "A-07", "Approval expires with quote validity (days)",
                    number=_d(rules.a_rules["A-07"]["days"])))
    for role, days in rules.a_rules["A-08"]["targets_business_days"].items():
        recs.append(Rec("A_08_" + role.replace(" ", "_"), "A-08", f"Target business days {role}",
                        number=_d(days), text=role))

    # ---- N-01 payment terms
    recs.append(Rec("N_01_STD", "N-01", "Standard payment terms (days)", number=_d(st["payment_terms_days"])))
    for i, b in enumerate(rules.n_bands("N-01"), 1):
        recs.append(Rec(f"N_01_B{i}", "N-01", f"Payment terms band {i}", lower=b.lower,
                        lower_inclusive=b.lower_inclusive, upper=b.upper, approvers=list(b.approvers),
                        allowed=b.allowed))
    # ---- N-02 billing frequency
    for value, approvers in n["N-02"]["values"].items():
        recs.append(Rec(f"N_02_{value.upper()}", "N-02", f"Billing {value}", text=value, approvers=list(approvers)))
    # ---- N-03 term
    n03 = n["N-03"]["rules"]
    recs.append(Rec("N_03_MAX", "N-03", "Term above max months", number=rules.n_condition_number("N-03", 0),
                    approvers=list(n03[0]["approvers"])))
    recs.append(Rec("N_03_STD", "N-03", "Standard terms (months)",
                    text=";".join(str(t) for t in st["term_months_allowed"]), approvers=list(n03[1]["approvers"])))
    # ---- N-04 step-up shape
    recs.append(Rec("N_04", "N-04", "Min Y1 ARR to ACV ratio", number=_d(n["N-04"]["min_y1_arr_to_acv"]),
                    approvers=list(n["N-04"]["approvers"])))
    # ---- N-05 renewal uplift cap
    up = st["renewal_uplift"]
    a05 = list(n["N-05"]["approvers"])
    recs.append(Rec("N_05_MIN_CAP", "N-05", "Uplift cap below min pct", number=_d(up["standard_cap_pct_min"]),
                    approvers=a05))
    recs.append(Rec("N_05_CYCLES", "N-05", "Uplift cap renewal cycles", number=_d(up["renewal_cycles"]),
                    approvers=a05))
    recs.append(Rec("N_05_EXCLUDED", "N-05", "Uplift cap on excluded families",
                    text=";".join(list(up["excluded_families"]) + list(up["excluded_line_types"])), approvers=a05))
    # ---- N-06 notice band by platform SKU (segment)
    a06 = list(n["N-06"]["approvers"])
    # One record per base platform SKU: DeveloperName N_06_<SKU with _>, Text_Value__c = the segment.
    # The routing Flow reads the segment (Q-10) and the notice band (N-06) from the same record.
    for sku, segment in rules.platform_segments().items():
        lo, hi = rules.notice_band(sku)
        recs.append(Rec("N_06_" + sku.replace("-", "_"), "N-06", f"Notice band {sku}", lower=_d(lo),
                        lower_inclusive=True, upper=_d(hi), text=segment, approvers=a06))
    # ---- N-07 opt-out: one allowed shape
    shape = n["N-07"]["allowed_shape"]
    recs.append(Rec("N_07", "N-07", "Opt-out min notice days", number=_d(shape["min_notice_days"]),
                    approvers=list(n["N-07"]["approvers"])))
    # ---- N-08 credit rollover
    recs.append(Rec("N_08", "N-08", "Credit rollover pct", lower=Decimal(0), upper=_d(n["N-08"]["max_pct"]),
                    approvers=list(n["N-08"]["approvers"])))
    recs.append(Rec("N_08_ABOVE", "N-08", "Credit rollover above max", lower=_d(n["N-08"]["max_pct"]),
                    allowed=bool(n["N-08"].get("above_max_allowed", False))))
    # ---- N-09 legal
    recs.append(Rec("N_09", "N-09", "Liability cap months above", number=_d(st["liability_cap_months"]),
                    approvers=list(n["N-09"]["approvers"])))
    # ---- N-10 currency
    recs.append(Rec("N_10", "N-10", "Only currency allowed", text=rules.currency, allowed=False))
    # ---- N-11 governing law
    recs.append(Rec("N_11", "N-11", "Standard governing law", text=st["governing_law"],
                    approvers=list(n["N-11"]["approvers"])))
    # ---- N-12 delayed start
    recs.append(Rec("N_12", "N-12", "Max days quote date to start", number=rules.n_condition_number("N-12"),
                    approvers=list(n["N-12"]["approvers"])))
    # ---- N-13 bonus credits
    for i, b in enumerate(rules.n_bands("N-13"), 1):
        recs.append(Rec(f"N_13_B{i}", "N-13", f"Bonus credits band {i}", lower=b.lower,
                        lower_inclusive=b.lower_inclusive, upper=b.upper, approvers=list(b.approvers),
                        allowed=b.allowed))
    # ---- P-06 credit tiers (sets Applicable_List__c) and P-12 academic factor
    for i, t in enumerate(rules.raw["credit_volume_tiers"]["tiers"], 1):
        recs.append(Rec(f"P_06_T{i}", "P-06", f"Credit tier {i} discount pct", lower=_d(t["min_qty"]),
                        lower_inclusive=True, upper=_d(t["max_qty"]), number=_d(t["discount_pct"])))
    ac = rules.raw["academic"]
    recs.append(Rec("P_12", "P-12", "Academic price factor", number=_d(ac["price_factor"]),
                    text=";".join(ac["applies_to_families"])))
    # ---- A-08 business-day calendar (DEC-48 A): one record per national holiday that falls on a
    # weekday; weekend holidays don't change a weekday count, so they aren't generated.
    for h in rules.raw["business_hours"].get("holiday_dates", []):
        if date.fromisoformat(h["date"]).weekday() < 5:
            recs.append(Rec("HOL_" + h["date"].replace("-", "_"), "A-08", f"Holiday {h['date']}",
                            date=h["date"], text=h["name"]))
    return recs


def _num(x: Decimal) -> str:
    s = format(x.normalize(), "f")
    return s


def _value(fname: str, rec: Rec, version: str) -> str:
    raw = {
        "Rule_Id__c": rec.rule_id,
        "Rules_Version__c": version,
        "Description__c": rec.description,
        "Lower__c": rec.lower,
        "Lower_Inclusive__c": rec.lower_inclusive,
        "Upper__c": rec.upper,
        "Number_Value__c": rec.number,
        "Text_Value__c": rec.text,
        "Date_Value__c": rec.date,
        "Approvers__c": ";".join(rec.approvers) if rec.approvers else None,
        "Allowed__c": rec.allowed,
    }[fname]
    if raw is None:
        return '<value xsi:nil="true"/>'
    if isinstance(raw, bool):
        return f'<value xsi:type="xsd:boolean">{"true" if raw else "false"}</value>'
    if isinstance(raw, Decimal):
        return f'<value xsi:type="xsd:double">{_num(raw)}</value>'
    if fname == "Date_Value__c":
        return f'<value xsi:type="xsd:date">{raw}</value>'
    return f'<value xsi:type="xsd:string">{escape(str(raw))}</value>'


def render(rec: Rec, version: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<CustomMetadata xmlns="http://soap.sforce.com/2006/04/metadata" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">',
        f"    <label>{escape(rec.label)}</label>",
        "    <protected>false</protected>",
    ]
    for f in FIELDS:
        lines += ["    <values>", f"        <field>{f}</field>", f"        {_value(f, rec, version)}", "    </values>"]
    lines.append("</CustomMetadata>")
    return "\n".join(lines) + "\n"


def generate(rules: Rules) -> dict[str, str]:
    recs = build_records(rules)
    names = [r.name for r in recs]
    dupes = {x for x in names if names.count(x) > 1}
    if dupes:
        raise SystemExit(f"duplicate record names: {sorted(dupes)}")
    return {f"{TYPE_NAME}.{r.name}.md-meta.xml": render(r, rules.version) for r in recs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rules", default=str(DEFAULT_RULES))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--check", action="store_true", help="only compare; exit 1 if files differ")
    args = ap.parse_args(argv)
    rules = load_rules(args.rules)
    files = generate(rules)
    out = Path(args.out)
    existing = {p.name for p in out.glob(f"{TYPE_NAME}.*.md-meta.xml")} if out.is_dir() else set()
    stale = sorted(name for name, body in files.items()
                   if not (out / name).is_file() or (out / name).read_text(encoding="utf-8") != body)
    extra = sorted(existing - set(files))
    if args.check:
        if stale or extra:
            print(f"Custom Metadata is stale vs rules v{rules.version}: changed {stale}, not in JSON {extra}")
            return 1
        print(f"Custom Metadata matches rules v{rules.version}: {len(files)} records")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (out / name).write_text(body, encoding="utf-8")
    for name in extra:
        print(f"note: {name} is no longer in the rules JSON; delete it and add it to a destructive change")
    print(f"wrote {len(files)} Deal_Desk_Rule records for rules v{rules.version} to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
