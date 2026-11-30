"""DD-014 step 7: read the order-form table (CL-ORD-01) and per-year credit schedules.

Strict parsers for the DD-006 formats (DEC-20 decision 5, option A): a value
written any other way is not read, never guessed. Each parser returns None when
the text isn't in the one format DD-006 writes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from dealdesk.contracts.library import MONTHS

_INT = re.compile(r"\d{1,3}(?:,\d{3})*")
_MONEY = re.compile(r"€(\d{1,3}(?:,\d{3})*\.\d{2})")
_PCT = re.compile(r"\d+(?:\.\d+)?")
_DATE = re.compile(r"(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})")
_YEAR = re.compile(r"Contract Year (\d+): (\d{1,3}(?:,\d{3})*)")


def _ws(text: str) -> str:
    return " ".join(text.split())


def parse_int(text: str) -> int | None:
    t = _ws(text)
    return int(t.replace(",", "")) if _INT.fullmatch(t) else None


def parse_money(text: str) -> Decimal | None:
    m = _MONEY.fullmatch(_ws(text))
    return Decimal(m.group(1).replace(",", "")) if m else None


def parse_percent(text: str) -> Decimal | None:
    t = _ws(text)
    return Decimal(t) if _PCT.fullmatch(t) else None


def parse_date(text: str) -> date | None:
    m = _DATE.fullmatch(_ws(text))
    if not m or m.group(1).startswith("0"):
        return None
    try:
        return date(int(m.group(3)), MONTHS.index(m.group(2)) + 1, int(m.group(1)))
    except ValueError:  # 31 February
        return None


def parse_schedule(text: str) -> list[int] | None:
    """'Contract Year 1: 100,000; Contract Year 2: 150,000' -> [100000, 150000].
    Years must run 1..n in order."""
    parts = _ws(text).split("; ")
    out: list[int] = []
    for i, part in enumerate(parts, start=1):
        m = _YEAR.fullmatch(part)
        if not m or int(m.group(1)) != i:
            return None
        out.append(int(m.group(2).replace(",", "")))
    return out


def parse_billing(text: str, phrases: dict[str, str]) -> str | None:
    t = _ws(text)
    for key, phrase in phrases.items():
        if t == phrase:
            return key
    return None


@dataclass
class OrderRow:
    line_no: int
    sku: str
    description: str
    contract_year: int
    quantity: int
    net_amount: Decimal
    free_months: int
    row_text: str


def parse_order_table(text: str, header: str) -> tuple[list[OrderRow], list[str]]:
    """Rows of the order-form table, plus any row that couldn't be read as written.

    Columns come from standard_v1.json: Line | SKU | Description | Contract year |
    Quantity | Net amount | Free months."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    rows: list[OrderRow] = []
    bad: list[str] = []
    if not lines or lines[0] != header:
        return rows, lines
    for ln in lines[1:]:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if len(cells) != 7:
            bad.append(ln)
            continue
        line_no, sku, desc, year, qty, net, free = cells
        q, amount = parse_int(qty), parse_money(net)
        if not (line_no.isdigit() and year.isdigit() and free.isdigit()) or q is None or amount is None \
                or not re.fullmatch(r"[A-Z0-9][A-Z0-9-]*", sku):
            bad.append(ln)
            continue
        rows.append(OrderRow(int(line_no), sku, desc, int(year), q, amount, int(free), ln))
    return rows, bad


def line_type(sku: str, rules: dict[str, Any]) -> str | None:
    for item in rules.get("price_book", []):
        if item.get("sku") == sku:
            return item.get("line_type")
    return None
