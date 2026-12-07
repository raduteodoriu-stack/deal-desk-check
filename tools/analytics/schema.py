"""DD-011 (DEC-63 A): the raw tables dbt reads, one per Salesforce object, all text.

Raw is loaded as text on purpose (ELT): staging models cast and rename, so a bad value fails a dbt
test with the row in view instead of failing the load. Every table has a `source` column:
`salesforce` (extract_sf.py) or `synthetic_history` (gen_history.py, DEC-64 A). The reconciliation
leg only ever reads `salesforce` rows.
"""
from __future__ import annotations

SOURCES = ("salesforce", "synthetic_history")

# table -> (columns, Salesforce object, SOQL field per column; None = derived / not in Salesforce)
RAW: dict[str, dict] = {
    "account": {
        "sobject": "Account",
        "where": "Account_Ref__c != null",
        "fields": {
            "account_id": "Id", "account_ref": "Account_Ref__c", "name": "Name",
            "country": "BillingCountryCode", "academic_verified": "Academic_Verified__c",
        },
    },
    "product": {
        "sobject": "Product2",
        "where": "SKU__c != null",
        "fields": {
            "product_id": "Id", "sku": "SKU__c", "name": "Name",
            "line_type": "Line_Type__c", "family": "Rule_Family__c",
        },
    },
    "opportunity": {
        "sobject": "Opportunity",
        "where": None,
        "fields": {
            "opportunity_id": "Id", "deal_id": "Deal_Id__c", "account_id": "AccountId", "name": "Name",
            "stage": "StageName", "close_date": "CloseDate", "booking_status": "Booking_Status__c",
            "booking_date": "Booking_Date__c", "queue_entered_at": "Queue_Entered_At__c",
            "booked_by": "Booked_By__r.Name", "booked_arr": "Booked_ARR__c", "acv": "ACV__c",
            "tcv": "TCV__c", "concession_value": "Concession_Value__c", "term_months": "Term_Months__c",
            "arr_y1": "ARR_Y1__c", "arr_y2": "ARR_Y2__c", "arr_y3": "ARR_Y3__c", "arr_y4": "ARR_Y4__c",
        },
    },
    "quote": {
        "sobject": "Quote",
        "where": None,
        "fields": {
            "quote_id": "Id", "opportunity_id": "OpportunityId", "account_id": "AccountId",
            "quote_key": "Quote_Key__c", "quote_number": "QuoteNumber", "status": "Status",
            "quote_date": "Quote_Date__c", "created_at": "CreatedDate", "deal_type": "Deal_Type__c",
            "segment": "Segment__c", "term_months": "Term_Months__c",
            "payment_terms_days": "Payment_Terms_Days__c", "required_approvers": "Required_Approvers__c",
            "approval_reasons": "Approval_Reasons__c", "blocking_rule": "Blocking_Rule__c",
        },
    },
    "quote_line": {
        "sobject": "QuoteLineItem",
        "where": None,
        "fields": {
            "line_id": "Id", "quote_id": "QuoteId", "line_no": "Line_No__c", "sku": "Line_SKU__c",
            "family": "Product2.Rule_Family__c", "line_kind": "Line_Kind__c",
            "contract_year": "Contract_Year__c", "quantity": "Quantity", "list_price": "ListPrice",
            "applicable_list": "Applicable_List__c", "discount_pct": "Discount", "net_amount": "TotalPrice",
            "bonus": "Bonus__c", "free_months": "Free_Months__c",
        },
    },
    "quote_approval": {
        "sobject": "Quote_Approval__c",
        "where": None,
        "fields": {
            "approval_id": "Id", "quote_id": "Quote__c", "role": "Role__c", "rules": "Rules__c",
            "status": "Status__c", "submitted_at": "Submitted_At__c", "decided_at": "Decided_At__c",
            "target_business_days": "Target_Business_Days__c",
        },
    },
    "contract_check": {
        "sobject": "Contract_Check__c",
        "where": None,
        "fields": {
            "check_id": "Id", "check_key": "Check_Key__c", "opportunity_id": "Opportunity__c",
            "outcome": "Outcome__c", "run_at": "Run_At__c", "is_latest": "Is_Latest__c",
            "is_cleared": "Is_Cleared__c", "cleared_at": "Cleared_At__c", "failed_rules": "Failed_Rules__c",
        },
    },
    "booking_event": {
        "sobject": "Booking_Event__c",
        "where": None,
        "fields": {
            "event_id": "Id", "opportunity_id": "Opportunity__c", "from_status": "From_Status__c",
            "to_status": "To_Status__c", "reason_code": "Reason_Code__c", "check_outcome": "Check_Outcome__c",
            "booked_arr": "Booked_ARR__c", "event_at": "Event_At__c",
        },
    },
}


def columns(table: str) -> list[str]:
    return list(RAW[table]["fields"]) + ["source"]


def soql(table: str) -> str:
    spec = RAW[table]
    q = f"SELECT {', '.join(spec['fields'].values())} FROM {spec['sobject']}"
    if spec["where"]:
        q += f" WHERE {spec['where']}"
    return q
