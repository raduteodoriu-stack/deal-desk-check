"""DD-008 export for DD-005: two CSVs per run, loaded with `sf data upsert bulk` (DEC-22 decision 7, DEC-23).

contract_checks.csv          one row per deal, upserted on Check_Key__c (= deal ID + run ID)
contract_check_findings.csv  one row per finding, upserted on Finding_Key__c (= check key + rule + item),
                             linked to its check through Contract_Check__r.Check_Key__c

Keys depend only on the deal, run ID, rule and compared item, so loading the same run
twice updates rows instead of duplicating them. No org-specific record IDs appear.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

CHECK_COLUMNS = ["Check_Key__c", "Opportunity__r.Deal_Id__c", "Outcome__c", "Failed_Rules__c", "Rules_Version__c",
                 "Run_At__c", "Security_Flag__c"]
FINDING_COLUMNS = ["Finding_Key__c", "Contract_Check__r.Check_Key__c", "Rule__c", "Severity__c", "Expected__c",
                   "Found__c", "Evidence__c", "Follows_From__c"]
_SLUG = re.compile(r"[^A-Za-z0-9]+")


def item_key(finding: dict[str, Any]) -> str:
    """Leaf of the compared field ('billing.payment_terms_days' -> 'payment_terms_days')."""
    raw = finding.get("field") or finding.get("item") or "item"
    leaf = raw.split(".", 1)[1] if raw.count(".") >= 1 and not raw.startswith("line_items") else raw
    return _SLUG.sub("_", leaf).strip("_")


def evidence(finding: dict[str, Any]) -> str:
    page = finding.get("page")
    snippet = finding.get("snippet") or ""
    text = f"p{page}: {snippet}" if page and snippet else (snippet or finding.get("note", ""))
    return text[:255]


def check_row(result: dict[str, Any], run_at: str) -> dict[str, str]:
    return {
        "Check_Key__c": result["check_key"],
        "Opportunity__r.Deal_Id__c": result["deal_id"],
        "Outcome__c": result["outcome"],
        "Failed_Rules__c": ";".join(result["failed_rules"]),
        "Rules_Version__c": result["rules_version"],
        "Run_At__c": run_at,
        "Security_Flag__c": "true" if result.get("security_flag") else "false",
    }


def finding_rows(result: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    used: dict[str, int] = {}
    for f in result["findings"]:
        base = f"{result['check_key']}-{f['rule']}-{item_key(f)}"
        used[base] = used.get(base, 0) + 1
        key = base if used[base] == 1 else f"{base}-{used[base]}"
        rows.append({
            "Finding_Key__c": key,
            "Contract_Check__r.Check_Key__c": result["check_key"],
            "Rule__c": f["rule"],
            "Severity__c": f["severity"],
            "Expected__c": f["expected"],
            "Found__c": f["found"],
            "Evidence__c": evidence(f),
            "Follows_From__c": f.get("follows_from") or "",
        })
    return rows


def write_csvs(results: list[dict[str, Any]], out_dir: str | Path, run_at: str) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    checks, findings = out / "contract_checks.csv", out / "contract_check_findings.csv"
    with checks.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CHECK_COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in results:
            w.writerow(check_row(r, run_at))
    with findings.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FINDING_COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in results:
            w.writerows(finding_rows(r))
    return checks, findings
