"""DD-004: data models matching the DD-003 JSON formats (tests/README.md).

Money and percentages arrive as strings and are held as Decimal. Results are
returned with money as strings, so no float ever touches a figure.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _In(BaseModel):
    """Input models keep unknown fields (e.g. previous_versions) without failing."""

    model_config = ConfigDict(extra="allow")


class BillingContact(_In):
    name: Optional[str] = None
    email: Optional[str] = None


class AccountContract(_In):
    contract_ref: str
    platform_sku: Optional[str] = None
    start_date: dt.date
    end_date: dt.date
    status: str
    account_ref: Optional[str] = None


class Account(_In):
    account_ref: str
    legal_name: Optional[str] = None
    vat_id: Optional[str] = None
    country: Optional[str] = None
    billing_contact: Optional[BillingContact] = None
    academic_verified: bool = False
    contracts: list[AccountContract] = Field(default_factory=list)


class RenewalUplift(_In):
    cap_pct: Optional[Decimal] = None
    basis: Optional[str] = None
    cpi_plus_pp: Optional[Decimal] = None
    cycles: Optional[int] = None  # None = every renewal
    applies_to: list[str] = Field(default_factory=list)


class OptOut(_In):
    at_month: int
    notice_days: int


class NonStandardTerms(_In):
    auto_renewal: bool = True
    non_renewal_notice_days: Optional[int] = None
    renewal_uplift: Optional[RenewalUplift] = None
    opt_out: Optional[OptOut] = None
    credit_rollover_pct: Decimal = Decimal("0")
    liability_cap_months: Optional[int] = None
    uncapped_liability: bool = False
    mfn: bool = False
    custom_sla_credits: bool = False
    custom_data_residency: bool = False
    governing_law: Optional[str] = None


    def unclassified(self) -> dict[str, Any]:
        """Terms the engine can't classify. Routed to Legal, never ignored."""
        extra = self.model_extra or {}
        return {k: v for k, v in extra.items() if v not in (None, False, "", [], {})}


class QuoteLine(_In):
    line_no: int
    sku: str
    contract_year: int
    quantity: Decimal
    list_price: Decimal
    applicable_list: Decimal
    discount_pct: Decimal = Decimal("0")
    net_amount: Decimal
    discount_approved_by: Optional[str] = None
    cpq_approval_ref: Optional[str] = None
    free_months: int = 0
    bonus: bool = False
    bonus_terms: Optional[dict[str, Any]] = None

    @field_validator("quantity", mode="before")
    @classmethod
    def _qty(cls, v: Any) -> Any:
        # quantities may be JSON numbers (0.5); go through str so no float leaks in
        return Decimal(str(v)) if v is not None else v


class Quote(_In):
    quote_number: str
    version: int
    quote_date: dt.date
    valid_until: Optional[dt.date] = None
    start_date: dt.date
    end_date: dt.date
    term_months: int
    currency: str
    deal_type: Literal["new", "expansion", "renewal"]
    account_ref: str
    payment_terms_days: int
    billing_frequency: str
    amended_contract_ref: Optional[str] = None
    non_standard_terms: NonStandardTerms
    lines: list[QuoteLine]
    approvals: list[dict[str, Any]] = Field(default_factory=list)


# ---- output ---------------------------------------------------------------

class Finding(BaseModel):
    rule: str
    message: str


class DiscountCheck(BaseModel):
    line: int
    sku: str
    contract_year: int
    discount_pct: str
    expected_net: str
    stated_net: str
    difference: str
    discount_approved_by: Optional[str]
    cpq_approval_ref: Optional[str]
    warnings: list[str]


class NonStandardTerm(BaseModel):
    rule: str
    detail: str


class Approver(BaseModel):
    role: str
    rules: list[str]
    reasons: list[str]


class Concession(BaseModel):
    type: Literal["free_months", "bonus_credits"]
    line: int
    sku: str
    contract_year: int
    value: str
    detail: str


class QuoteReviewResult(BaseModel):
    quote_number: str
    version: int
    rules_version: str
    valid: bool
    blocking: list[Finding]
    warnings: list[Finding]
    discount_checks: list[DiscountCheck]
    segment: Optional[str]
    arr_schedule: Optional[list[str]]
    booked_arr: Optional[str]
    step_ups: Optional[list[str]]
    acv: Optional[str]
    tcv: Optional[str]
    concession_value: Optional[str]
    concessions: list[Concession]
    non_standard_terms: list[NonStandardTerm]
    approvers: list[Approver]
    not_allowed: list[Finding]

    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
