"""DD-004: rules loader.

Loads one deal desk rules file by path and exposes typed accessors. Every
threshold the engine uses comes from here; no threshold lives in engine code.
The loader never falls back to defaults: a missing file, unreadable JSON, a
missing section or an unexpected version stops with RulesError.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

REQUIRED_SECTIONS = (
    "rules_version",
    "currency",
    "standard_terms",
    "price_book",
    "credit_volume_tiers",
    "academic",
    "quote_validation",
    "parallel_approvers",
    "approval_rules",
    "non_standard_terms",
)

_FILENAME_VERSION = re.compile(r"_v(\d+\.\d+)\.json$")
_NUMBER_AFTER = re.compile(r">\s*(\d+(?:\.\d+)?)")


class RulesError(Exception):
    """The rules file can't be used. Never caught to fall back to defaults."""


def dec(value: Any) -> Decimal | None:
    """Money and percentages as Decimal, parsed from their string form."""
    if value is None:
        return None
    return Decimal(str(value))


@dataclass(frozen=True)
class Band:
    """One band of a threshold rule. Bounds are Decimal; None = open."""

    lower: Decimal | None
    lower_inclusive: bool
    upper: Decimal | None
    approvers: tuple[str, ...]
    allowed: bool

    def contains(self, x: Decimal) -> bool:
        if self.lower is not None:
            if self.lower_inclusive and x < self.lower:
                return False
            if not self.lower_inclusive and x <= self.lower:
                return False
        if self.upper is not None and x > self.upper:
            return False
        return True


def _bands(raw: list[dict]) -> list[Band]:
    out = []
    for b in raw:
        if "min_incl" in b:
            lower, incl = dec(b["min_incl"]), True
        else:
            lower, incl = dec(b.get("min_excl")), False
        out.append(
            Band(
                lower=lower,
                lower_inclusive=incl,
                upper=dec(b.get("max_incl")),
                approvers=tuple(b.get("approvers", [])),
                allowed=b.get("allowed", True),
            )
        )
    return out


def find_band(bands: list[Band], x: Decimal) -> Band | None:
    for b in bands:
        if b.contains(x):
            return b
    return None


class Rules:
    """Typed view over one rules file."""

    def __init__(self, data: dict, source: Path | None = None):
        missing = [s for s in REQUIRED_SECTIONS if s not in data]
        if missing:
            raise RulesError(f"rules file {source} is missing sections: {missing}")
        self.raw = data
        self.source = source
        self.version: str = str(data["rules_version"])
        self.currency: str = data["currency"]
        self.standard = data["standard_terms"]
        self.price_book: dict[str, dict] = {p["sku"]: p for p in data["price_book"]}
        self.q_rules: dict[str, dict] = {q["id"]: q for q in data["quote_validation"]}
        self.n_rules: dict[str, dict] = {n["id"]: n for n in data["non_standard_terms"]}
        self.a_rules: dict[str, dict] = {a["id"]: a for a in data["approval_rules"]}
        self.role_order: list[str] = list(data["parallel_approvers"])

    # ---- price book -------------------------------------------------------
    def sku(self, sku: str) -> dict | None:
        return self.price_book.get(sku)

    def platform_segments(self) -> dict[str, str]:
        """Base platform SKU -> segment name (from the N-06 segment table)."""
        table = self.standard["non_renewal_notice_days_standard_by_segment"]
        return {k: v["segment"] for k, v in table.items() if isinstance(v, dict)}

    def notice_band(self, platform_sku: str) -> tuple[int, int]:
        row = self.standard["non_renewal_notice_days_standard_by_segment"][platform_sku]
        return int(row["min_days"]), int(row["max_days"])

    def credit_tier_pct(self, qty: Decimal) -> Decimal:
        """P-06: credit volume tier discount % for one contract year's committed quantity."""
        for t in self.raw["credit_volume_tiers"]["tiers"]:
            lo = Decimal(str(t["min_qty"]))
            hi = None if t["max_qty"] is None else Decimal(str(t["max_qty"]))
            if qty >= lo and (hi is None or qty <= hi):
                return dec(t["discount_pct"])
        return Decimal("0")  # below the lowest tier: no tier discount (Q-05 warns separately)

    @property
    def academic_factor(self) -> Decimal:
        return dec(self.raw["academic"]["price_factor"])

    @property
    def academic_families(self) -> set[str]:
        return set(self.raw["academic"]["applies_to_families"])

    # ---- Q-rules ------------------------------------------------------------
    def q_severity(self, rule_id: str) -> str:
        return self.q_rules[rule_id]["severity"]

    @property
    def q11_tolerance(self) -> Decimal:
        return dec(self.q_rules["Q-11"]["tolerance_eur"])

    @property
    def q12_fields(self) -> list[str]:
        return list(self.q_rules["Q-12"]["fields"])

    # ---- N-rules ------------------------------------------------------------
    def n_bands(self, rule_id: str) -> list[Band]:
        return _bands(self.n_rules[rule_id]["bands"])

    def n_condition_number(self, rule_id: str, index: int | None = None) -> Decimal:
        """Read the number after '>' in a rule's condition text (N-03, N-12)."""
        rule = self.n_rules[rule_id]
        text = rule["rules"][index]["condition"] if index is not None else rule["condition"]
        m = _NUMBER_AFTER.search(text)
        if not m:
            raise RulesError(f"{rule_id}: no threshold found in condition {text!r}")
        return Decimal(m.group(1))

    # ---- A-rules ------------------------------------------------------------
    def tcv_threshold(self, rule_id: str) -> Decimal:
        return dec(self.a_rules[rule_id]["tcv_threshold"])

    def a_approvers(self, rule_id: str) -> list[str]:
        return list(self.a_rules[rule_id]["approvers"])


def load_rules(path: str | Path, expected_version: str | None = None) -> Rules:
    """Load a rules file. Stops on any problem; never falls back to defaults."""
    p = Path(path)
    if not p.is_file():
        raise RulesError(f"rules file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RulesError(f"rules file unreadable: {p}: {exc}") from exc
    rules = Rules(data, source=p)
    m = _FILENAME_VERSION.search(p.name)
    if m and m.group(1) != rules.version:
        raise RulesError(
            f"rules file name says v{m.group(1)} but rules_version is {rules.version}: {p}"
        )
    if expected_version is not None and str(expected_version) != rules.version:
        raise RulesError(
            f"expected rules version {expected_version}, file {p} is {rules.version}"
        )
    return rules
