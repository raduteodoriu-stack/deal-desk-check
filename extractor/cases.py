"""DD-007 test cases that are not DD-003 deals.

UV-01, the unreadable-value case (DD-007 acceptance criterion, DEC-32): DL-03's
contract with "45 days" written as "forty-five (45) days" in CL-PAY-01. The value
is unchanged (DL-03's approved payment terms are 45 days), only its format. DD-014's
strict parser can't read it (DEC-20 decision 5), so CL-PAY-01 is queued, and DD-007
must return payment_terms_days = 45 with a verified snippet. Built in memory from
signed-off files; nothing is written to tests/deals and no answer key changes.
"""
from __future__ import annotations

from typing import Any

from dealdesk.contracts.library import load_json
from dealdesk.precheck.run import DEALS_DIR, Precheck

UV_ID = "UV-01"
UV_SOURCE = "DL-03"
UV_FROM = "Payment is due within 45 days of the invoice date"
UV_TO = "Payment is due within forty-five (45) days of the invoice date"


def unreadable_value_case(precheck: Precheck | None = None) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any], str]:
    """(case_id, precheck_report, precheck_extraction, account, contract_text)."""
    src = DEALS_DIR / UV_SOURCE
    text = (src / "contract.txt").read_text(encoding="utf-8")
    if text.count(UV_FROM) != 1:
        raise ValueError(f"{UV_SOURCE} no longer states '{UV_FROM}' exactly once")
    text = text.replace(UV_FROM, UV_TO)
    extraction, report = (precheck or Precheck()).run_text(text, UV_ID)
    return UV_ID, report, extraction, load_json(src / "account.json"), text
