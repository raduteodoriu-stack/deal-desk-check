"""DD-005: build the CSVs that load the DD-003 test data into the Developer Edition org.

Synthetic data only (DD-003). Every row carries a load key (Account_Ref__c, Contract_Ref__c, SKU__c,
Pricebook_Key__c, Deal_Id__c, Quote_Key__c, Line_Key__c) so `sf data upsert bulk` updates on a re-run
instead of duplicating. Parents are linked by those keys, never by org record IDs, except two places
Salesforce gives no other way: the standard price book ID and the price book entry IDs, which you
query once and pass in (see tools/sf/load_test_data.md).

Billing contacts (names, emails) are NOT loaded: nothing in the slice needs them (GDPR data minimisation).

    python tools/sf/build_test_data.py                                   # step 1: everything except PBEs and lines
    python tools/sf/build_test_data.py --std-pricebook-id 01s...         # step 2: + price book entries
    python tools/sf/build_test_data.py --pbe-ids out/sf/pbe_ids.csv      # step 3: + quote lines

Add --ae-username (or set SF_AE_USERNAME) so the AE user owns every opportunity and quote: A-06 and
the "owner can't clear" rule are tested against her, not the admin who runs the load. The username is
org-specific, so it is passed in, never stored in the repo.

Output goes to out/sf/ (git-ignored, like the DD-008 CSVs).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dealdesk.rules import Rules, load_rules  # noqa: E402

RULES = ROOT / "rules" / "deal_desk_rules_v1.4.json"
QUOTES_DIR = ROOT / "tests" / "quotes"
DEALS_DIR = ROOT / "tests" / "deals"
OUT = ROOT / "out" / "sf"

PB_STD, PB_ACAD = "MOP-STD", "MOP-ACAD"
PRICEBOOKS = [(PB_STD, "MoP Standard", False), (PB_ACAD, "MoP Academic", True)]


def _write(path: Path, columns: list[str], rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r.get(c)) for c in columns})
    return path


def _b(x: bool) -> str:
    return "true" if x else "false"


def _num(x) -> str:
    if x is None:
        return ""
    d = Decimal(str(x))
    return format(d.normalize(), "f") if d == d.to_integral() else str(d)


# ---------------------------------------------------------------- loading the DD-003 cases
def load_cases() -> tuple[list[dict], list[dict]]:
    """Returns (quote cases QT-xx, deal cases DL-xx). Each case: quote, account, opportunity (deals only)."""
    quotes = []
    for f in sorted(QUOTES_DIR.glob("QT-*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        quotes.append({"key": d["case_id"], "quote": d["quote"], "account": d["account"]})
    deals = []
    for d in sorted(p for p in DEALS_DIR.iterdir() if p.is_dir() and p.name.startswith("DL-")):
        deals.append({
            "key": d.name,
            "quote": json.loads((d / "quote.json").read_text(encoding="utf-8")),
            "account": json.loads((d / "account.json").read_text(encoding="utf-8")),
            "opportunity": json.loads((d / "opportunity.json").read_text(encoding="utf-8")),
        })
    return quotes, deals


# ---------------------------------------------------------------- price book
def product_rows(rules: Rules) -> list[dict]:
    rows = []
    for p in rules.raw["price_book"]:
        rows.append({
            "SKU__c": p["sku"], "ProductCode": p["sku"], "Name": p["name"], "IsActive": "true",
            "Rule_Id__c": p["id"], "Rule_Family__c": p["family"], "Line_Type__c": p["line_type"],
            "Academic_Eligible__c": _b(bool(p.get("academic_eligible"))),
            "Is_Base_Platform__c": _b(p["sku"] in rules.platform_segments()),
            "Description": f"{p['id']} {p['name']}, per {p['unit']}. Fictional price.",
        })
    return rows


def pricebook_rows() -> list[dict]:
    return [{"Pricebook_Key__c": k, "Name": n, "IsActive": "true", "Is_Academic__c": _b(a),
             "Description": "P-12 academic price book: 0.60 x list on platform and support" if a
             else "MoP Cloud list prices (rules JSON price_book)"} for k, n, a in PRICEBOOKS]


def academic_price(rules: Rules, p: dict) -> Decimal:
    lst = Decimal(p["list_price"])
    if p.get("academic_eligible") and p["family"] in rules.academic_families:
        return (lst * rules.academic_factor).quantize(Decimal("0.01"))
    return lst


def pbe_rows(rules: Rules, std_pricebook_id: str) -> tuple[list[dict], list[dict]]:
    """Standard price book entries (by ID) and the two custom price books (by key).
    CMP-CRED is one entry at 1.00: the tier price goes on the line as Applicable_List__c (card B)."""
    std, custom = [], []
    for p in rules.raw["price_book"]:
        std.append({"Pricebook2Id": std_pricebook_id, "Product2.SKU__c": p["sku"], "UnitPrice": p["list_price"],
                    "IsActive": "true", "UseStandardPrice": "false"})
        custom.append({"Pricebook2.Pricebook_Key__c": PB_STD, "Product2.SKU__c": p["sku"], "UnitPrice": p["list_price"],
                       "IsActive": "true", "UseStandardPrice": "false"})
        custom.append({"Pricebook2.Pricebook_Key__c": PB_ACAD, "Product2.SKU__c": p["sku"],
                       "UnitPrice": f"{academic_price(rules, p):.2f}", "IsActive": "true", "UseStandardPrice": "false"})
    return std, custom


# ---------------------------------------------------------------- accounts and contracts
def account_rows(cases: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for c in cases:
        a = c["account"]
        seen.setdefault(a["account_ref"], {
            "Account_Ref__c": a["account_ref"], "Name": a["legal_name"], "VAT_Id__c": a.get("vat_id"),
            "BillingCountryCode": a.get("country"), "Academic_Verified__c": _b(bool(a.get("academic_verified"))),
        })
    return list(seen.values())


def _months_between(start: str, end: str) -> int:
    y1, m1, _ = map(int, start.split("-"))
    y2, m2, _ = map(int, end.split("-"))
    return (y2 - y1) * 12 + (m2 - m1) + 1


def contract_rows(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """Insert as Draft first, then a second upsert activates the ones marked Active
    (Salesforce doesn't accept a contract created directly as Activated)."""
    draft, activate, seen = [], [], set()
    for c in cases:
        a = c["account"]
        for ct in a.get("contracts", []):
            if ct["contract_ref"] in seen:
                continue
            seen.add(ct["contract_ref"])
            draft.append({"Contract_Ref__c": ct["contract_ref"], "Account.Account_Ref__c": a["account_ref"],
                          "StartDate": ct["start_date"], "ContractTerm": _months_between(ct["start_date"], ct["end_date"]),
                          "Platform_SKU__c": ct.get("platform_sku"), "Status": "Draft"})
            if ct.get("status") == "Active":
                activate.append({"Contract_Ref__c": ct["contract_ref"], "Status": "Activated"})
    return draft, activate


# ---------------------------------------------------------------- opportunities, quotes, lines
def is_academic_quote(rules: Rules, quote: dict) -> bool:
    """A quote is on the academic price book when any line carries the P-12 academic price
    (that is how DD-003 writes it; Q-08 then checks the account)."""
    for ln in quote["lines"]:
        p = rules.sku(ln["sku"])
        if p and academic_price(rules, p) != Decimal(p["list_price"]) and Decimal(ln["applicable_list"]) == academic_price(rules, p):
            return True
    return False


def opportunity_rows(rules: Rules, quotes: list[dict], deals: list[dict]) -> list[dict]:
    rows = []
    for c in quotes:  # one open opportunity per QT quote, keyed by the quote case ID
        q = c["quote"]
        rows.append({"Deal_Id__c": c["key"], "Name": f"{c['key']} {c['account']['legal_name']}"[:120],
                     "Account.Account_Ref__c": c["account"]["account_ref"], "StageName": "Proposal/Price Quote",
                     "CloseDate": q["valid_until"], "Term_Months__c": q["term_months"],
                     "Pricebook2.Pricebook_Key__c": PB_ACAD if is_academic_quote(rules, q) else PB_STD,
                     "Amended_Contract__r.Contract_Ref__c": q.get("amended_contract_ref")})
    for c in deals:  # DL deals arrive Closed Won with their booked figures; the Flow sets Checking
        o, q = c["opportunity"], c["quote"]
        rows.append({"Deal_Id__c": o["deal_id"], "Name": f"{o['deal_id']} {c['account']['legal_name']}"[:120],
                     "Account.Account_Ref__c": o["account_ref"], "StageName": o["stage"], "CloseDate": o["close_date"],
                     "Term_Months__c": o["term_months"], "Booked_ARR__c": o["booked_arr"], "ACV__c": o["acv"],
                     "TCV__c": o["tcv"], "Concession_Value__c": o["concession_value"],
                     "Pricebook2.Pricebook_Key__c": PB_ACAD if is_academic_quote(rules, q) else PB_STD,
                     "Amended_Contract__r.Contract_Ref__c": o.get("amended_contract_ref"),
                     **arr_schedule_columns(o["arr_schedule"])})
    return rows


ARR_YEARS = 4  # longest term in the test set is 48 months (QT-05); DL deals run up to 36


def arr_schedule_columns(schedule: list) -> dict:
    """DD-010 (DEC-62 A): ARR_Y1__c..ARR_Y4__c from the deal's contracted ARR schedule (DD-002 ARR_y)."""
    if len(schedule) > ARR_YEARS:
        raise ValueError(f"ARR schedule has {len(schedule)} years; the org has fields for {ARR_YEARS}")
    return {f"ARR_Y{y}__c": (schedule[y - 1] if y <= len(schedule) else None) for y in range(1, ARR_YEARS + 1)}


def queue_backfill_rows(deals: list[dict], checks_csv: Path) -> list[dict]:
    """DD-010: Queue_Entered_At__c for deals that went Closed Won before the field existed.

    Uses the Run_At__c of each deal's first DD-008 check (the moment it was in the queue at the latest);
    deals without a check are left out. One-off: a fresh load gets the stamp from DD_Opportunity_Closed_Won.
    """
    if not checks_csv.exists():
        return []
    with checks_csv.open(encoding="utf-8") as fh:
        first: dict[str, str] = {}
        for r in csv.DictReader(fh):
            deal = r["Opportunity__r.Deal_Id__c"]
            first[deal] = min(first.get(deal, r["Run_At__c"]), r["Run_At__c"])
    return [{"Deal_Id__c": c["key"], "Queue_Entered_At__c": first[c["key"]]} for c in deals if c["key"] in first]


OPP_COLUMNS = ["Deal_Id__c", "Name", "Account.Account_Ref__c", "StageName", "CloseDate", "Term_Months__c",
               "Booked_ARR__c", "ACV__c", "TCV__c", "Concession_Value__c", "Pricebook2.Pricebook_Key__c",
               "Amended_Contract__r.Contract_Ref__c", "ARR_Y1__c", "ARR_Y2__c", "ARR_Y3__c", "ARR_Y4__c"]

QUOTE_COLUMNS = ["Quote_Key__c", "Name", "Opportunity.Deal_Id__c", "Pricebook2.Pricebook_Key__c", "Status",
                 "ExpirationDate", "Quote_Date__c", "Start_Date__c", "End_Date__c", "Term_Months__c", "Deal_Type__c",
                 "Currency_Code__c", "Payment_Terms_Days__c", "Billing_Frequency__c", "Auto_Renewal__c",
                 "Non_Renewal_Notice_Days__c", "Uplift_Cap_Pct__c", "Uplift_Cap_Basis__c", "Uplift_Cap_Cycles__c",
                 "Uplift_Cap_On_Usage__c", "Opt_Out__c", "Opt_Out_At_Month__c", "Opt_Out_Notice_Days__c",
                 "Credit_Rollover_Pct__c", "Liability_Cap_Months__c", "Uncapped_Liability__c", "MFN__c",
                 "Custom_SLA_Credits__c", "Custom_Data_Residency__c", "Governing_Law__c",
                 "Amended_Contract__r.Contract_Ref__c"]


def quote_row(rules: Rules, key: str, q: dict) -> dict:
    n = q["non_standard_terms"]
    up = n.get("renewal_uplift") or {}
    opt = n.get("opt_out") or {}
    excluded = set(rules.standard["renewal_uplift"]["excluded_families"]) | set(rules.standard["renewal_uplift"]["excluded_line_types"])
    return {
        "Quote_Key__c": key, "Name": f"{key} {q['quote_number']} v{q['version']}",
        "Opportunity.Deal_Id__c": key, "Pricebook2.Pricebook_Key__c": PB_ACAD if is_academic_quote(rules, q) else PB_STD,
        "Status": "Draft", "ExpirationDate": q["valid_until"], "Quote_Date__c": q["quote_date"],
        "Start_Date__c": q["start_date"], "End_Date__c": q["end_date"], "Term_Months__c": q["term_months"],
        "Deal_Type__c": q["deal_type"], "Currency_Code__c": q["currency"],
        "Payment_Terms_Days__c": q["payment_terms_days"], "Billing_Frequency__c": q["billing_frequency"],
        "Auto_Renewal__c": _b(bool(n.get("auto_renewal", True))),
        "Non_Renewal_Notice_Days__c": n.get("non_renewal_notice_days"),
        # Percent fields: the API value is the number shown (3 = 3%), not a fraction
        "Uplift_Cap_Pct__c": _num(up.get("cap_pct")) if up else None,
        "Uplift_Cap_Basis__c": up.get("basis") if up else None,
        "Uplift_Cap_Cycles__c": up.get("cycles") if up else None,
        "Uplift_Cap_On_Usage__c": _b(bool(set(up.get("applies_to") or []) & excluded)),
        "Opt_Out__c": _b(bool(opt)), "Opt_Out_At_Month__c": opt.get("at_month"), "Opt_Out_Notice_Days__c": opt.get("notice_days"),
        "Credit_Rollover_Pct__c": _num(n.get("credit_rollover_pct") or 0),
        "Liability_Cap_Months__c": n.get("liability_cap_months"),
        "Uncapped_Liability__c": _b(bool(n.get("uncapped_liability"))), "MFN__c": _b(bool(n.get("mfn"))),
        "Custom_SLA_Credits__c": _b(bool(n.get("custom_sla_credits"))),
        "Custom_Data_Residency__c": _b(bool(n.get("custom_data_residency"))),
        "Governing_Law__c": n.get("governing_law"),
        "Amended_Contract__r.Contract_Ref__c": q.get("amended_contract_ref"),
    }


# User.Username is an idLookup field, so bulk upserts can match on it. Quote.Owner is polymorphic
# (a user or a queue), so the Bulk API needs the object type in front of it.
OPP_OWNER_COLUMN = "Owner.Username"
QUOTE_OWNER_COLUMN = "User:Owner.Username"


def with_owner(columns: list[str], rows: list[dict], username: Optional[str], column: str) -> tuple[list[str], list[dict]]:
    """Add the AE as owner of every row when a username is given; otherwise leave the loader as owner."""
    if not username:
        return columns, rows
    return columns + [column], [{**r, column: username} for r in rows]


LINE_COLUMNS = ["Line_Key__c", "Quote.Quote_Key__c", "PricebookEntryId", "Line_No__c", "Contract_Year__c", "Quantity",
                "UnitPrice", "Discount", "Bonus__c", "Free_Months__c", "Discount_Approved_By__c", "CPQ_Approval_Ref__c"]


def line_rows(rules: Rules, quotes: list[dict], pbe_ids: dict[tuple[str, str], str]) -> list[dict]:
    """UnitPrice = the applicable list on the line, Discount = the CPQ discount, so Salesforce's
    TotalPrice equals the DD-003 net amount. Bonus lines go in at 100% discount (net 0, N-13).
    The QT-12 line that DD-003 wrote with a wrong net (the Q-11 warning case) come out at the
    consistent net in Salesforce: Q-11 is a CPQ data check and stays outside the slice (DEC-16)."""
    rows = []
    for c in quotes:
        q = c["quote"]
        pb = PB_ACAD if is_academic_quote(rules, q) else PB_STD
        for ln in q["lines"]:
            qty, unit = Decimal(str(ln["quantity"])), Decimal(ln["applicable_list"])
            disc = Decimal("100") if ln.get("bonus") else Decimal(ln["discount_pct"])
            try:
                pbe = pbe_ids[(pb, ln["sku"])]
            except KeyError:
                raise SystemExit(f"no price book entry for {ln['sku']} in {pb}: re-run the PBE query (load_test_data.md step 6)")
            rows.append({"Line_Key__c": f"{c['key']}-{ln['line_no']}", "Quote.Quote_Key__c": c["key"],
                         "PricebookEntryId": pbe, "Line_No__c": ln["line_no"], "Contract_Year__c": ln["contract_year"],
                         "Quantity": _num(qty), "UnitPrice": _num(unit), "Discount": _num(disc),
                         "Bonus__c": _b(bool(ln.get("bonus"))), "Free_Months__c": ln.get("free_months") or 0,
                         "Discount_Approved_By__c": ln.get("discount_approved_by"),
                         "CPQ_Approval_Ref__c": ln.get("cpq_approval_ref")})
    return rows


def read_pbe_ids(path: Path) -> dict[tuple[str, str], str]:
    """Reads `sf data query ... --result-format csv` output: Id, Pricebook2.Pricebook_Key__c, Product2.SKU__c."""
    out = {}
    with path.open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[(r["Pricebook2.Pricebook_Key__c"], r["Product2.SKU__c"])] = r["Id"]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rules", default=str(RULES))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--std-pricebook-id", help="ID of the org's Standard Price Book (step 2)")
    ap.add_argument("--pbe-ids", help="CSV from the price book entry query (step 3)")
    ap.add_argument("--ae-username", default=os.environ.get("SF_AE_USERNAME"),
                    help="username of the AE user who owns the opportunities and quotes (default: $SF_AE_USERNAME)")
    args = ap.parse_args(argv)
    rules = load_rules(args.rules)
    out = Path(args.out)
    quotes, deals = load_cases()
    all_cases = quotes + deals
    written = [
        _write(out / "01_accounts.csv", ["Account_Ref__c", "Name", "VAT_Id__c", "BillingCountryCode", "Academic_Verified__c"], account_rows(all_cases)),
    ]
    draft, activate = contract_rows(all_cases)
    written += [
        _write(out / "02_contracts_draft.csv", ["Contract_Ref__c", "Account.Account_Ref__c", "StartDate", "ContractTerm", "Platform_SKU__c", "Status"], draft),
        _write(out / "03_contracts_activate.csv", ["Contract_Ref__c", "Status"], activate),
        _write(out / "04_products.csv", ["SKU__c", "ProductCode", "Name", "IsActive", "Rule_Id__c", "Rule_Family__c", "Line_Type__c", "Academic_Eligible__c", "Is_Base_Platform__c", "Description"], product_rows(rules)),
        _write(out / "05_pricebooks.csv", ["Pricebook_Key__c", "Name", "IsActive", "Is_Academic__c", "Description"], pricebook_rows()),
        _write(out / "08_opportunities.csv", *with_owner(OPP_COLUMNS, opportunity_rows(rules, quotes, deals), args.ae_username, OPP_OWNER_COLUMN)),
        _write(out / "09_quotes.csv", *with_owner(QUOTE_COLUMNS, [quote_row(rules, c["key"], c["quote"]) for c in quotes], args.ae_username, QUOTE_OWNER_COLUMN)),
    ]
    backfill = queue_backfill_rows(deals, ROOT / "out" / "contract_checks.csv")
    if backfill:
        written.append(_write(out / "11_queue_backfill.csv", ["Deal_Id__c", "Queue_Entered_At__c"], backfill))
    if args.std_pricebook_id:
        std, custom = pbe_rows(rules, args.std_pricebook_id)
        cols = ["Pricebook2Id", "Product2.SKU__c", "UnitPrice", "IsActive", "UseStandardPrice"]
        written.append(_write(out / "06_pbe_standard.csv", cols, std))
        written.append(_write(out / "07_pbe_custom.csv", ["Pricebook2.Pricebook_Key__c"] + cols[1:], custom))
    if args.pbe_ids:
        written.append(_write(out / "10_quote_lines.csv", LINE_COLUMNS, line_rows(rules, quotes, read_pbe_ids(Path(args.pbe_ids)))))
    if not args.ae_username:
        print("note: no --ae-username / SF_AE_USERNAME, so you will own the opportunities and quotes (A-06 and owner tests need the AE)")
    for p in written:
        n = sum(1 for _ in p.open(encoding="utf-8")) - 1
        print(f"{p.relative_to(ROOT) if p.is_relative_to(ROOT) else p}: {n} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
