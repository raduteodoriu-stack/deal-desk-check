"""DD-009: the check service n8n calls, the contract upload plan and the workflow file."""
from __future__ import annotations

import json
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from dealdesk.pipeline.check import (
    CheckError, Engine, ReplayOrLive, check, next_run_no, opportunity_from_sf, pipeline_error, plan,
)
from dealdesk.pipeline.serve import App
from extractor.base import Ledger, Provider, ProviderError

REPO = Path(__file__).resolve().parents[1]
DEALS = REPO / "tests" / "deals"
WORKFLOW = REPO / "n8n" / "dd009_contract_check.workflow.json"
OBJECTS = REPO / "salesforce" / "force-app" / "main" / "default" / "objects"
V2 = REPO / "tests" / "pipeline" / "DL-07_contract_v2.txt"
sys.path.insert(0, str(REPO / "tools" / "sf"))
import upload_contracts  # noqa: E402


@pytest.fixture(scope="module")
def engine() -> Engine:
    return Engine()


def no_spend() -> Ledger:
    return Ledger(None, Decimal("4"))


def sf_opp(deal: str, **over) -> dict:
    o = json.loads((DEALS / deal / "opportunity.json").read_text(encoding="utf-8"))
    rec = {"Id": f"006{deal}", "Deal_Id__c": deal, "StageName": "Closed Won", "Booking_Status__c": "Blocked",
           "Booked_ARR__c": float(o["booked_arr"]), "ACV__c": float(o["acv"]), "TCV__c": float(o["tcv"]),
           "Concession_Value__c": float(o["concession_value"]), "Term_Months__c": float(o["term_months"]),
           "CloseDate": o["close_date"], "Contract_Checks__r": None}
    rec.update(over)
    return rec


def run(engine, deal, text=None, live=None, **opp):
    text = text if text is not None else (DEALS / deal / "contract.txt").read_text(encoding="utf-8")
    return check({"deal_id": deal, "contract_text": text, "content_version_id": "068000000000001AAA", "run_no": 2,
                  "opportunity": sf_opp(deal, **opp)}, engine, ledger=no_spend(), live=live, run_at="2026-12-08T20:00:00Z")


# ---------------------------------------------------------------- check: same answers as DD-008


@pytest.mark.parametrize("deal", sorted(p.name for p in DEALS.glob("DL-*")))
def test_service_matches_the_offline_check(engine, deal):
    """Contract text in, Salesforce figures in: same outcome, rules and findings as the committed DD-008 result."""
    ref = json.loads((DEALS / deal / "contract_check_result.json").read_text(encoding="utf-8"))
    r = run(engine, deal)
    assert (r["outcome"], r["failed_rules"]) == (ref["outcome"], ref["failed_rules"])
    found = [(f["Rule__c"], f["Expected__c"], f["Found__c"]) for f in (r["findings_body"] or {"records": []})["records"]]
    assert found == [(f["rule"], f["expected"], f["found"]) for f in ref["findings"]]
    assert r["llm"]["cost_eur"] == "0.0000"   # replayed, nothing spent


def test_corrected_contract_passes(engine):
    v1 = (DEALS / "DL-07" / "contract.txt").read_text(encoding="utf-8").splitlines()
    v2 = V2.read_text(encoding="utf-8").splitlines()
    diff = [(a, b) for a, b in zip(v1, v2) if a != b]
    assert len(v1) == len(v2) and diff == [("Customer VAT ID: ESB12345687", "Customer VAT ID: ESB12345678")]
    assert run(engine, "DL-07")["outcome"] == "BLOCK"
    r = run(engine, "DL-07", V2.read_text(encoding="utf-8"))
    assert r["outcome"] == "PASS" and r["findings_body"] is None and r["summary"] == ""
    assert "Ready to Book" in r["message"]


def test_salesforce_figures_are_what_gets_compared(engine):
    """C-10 reads Booked ARR from the org, not from the repo file."""
    r = run(engine, "DL-01", Booked_ARR__c=1.0)
    assert r["outcome"] == "BLOCK" and "C-10" in r["failed_rules"]


def test_crlf_text_is_the_same_contract(engine):
    text = (DEALS / "DL-08" / "contract.txt").read_text(encoding="utf-8").replace("\n", "\r\n")
    assert run(engine, "DL-08", text)["failed_rules"] == ["C-11"]


def test_salesforce_bodies(engine):
    r = run(engine, "DL-08")
    rec = r["check_body"]["records"][0]
    assert r["check_body"]["allOrNone"] is True
    assert rec["attributes"] == {"type": "Contract_Check__c"} and rec["Check_Key__c"] == "DL-08-R002"
    assert rec["Opportunity__r"] == {"Deal_Id__c": "DL-08"} and rec["Contract_Version_Id__c"] == "068000000000001AAA"
    assert rec["Outcome__c"] == "BLOCK" and rec["Security_Flag__c"] is False
    f = r["findings_body"]["records"][0]
    assert f["Contract_Check__r"] == {"Check_Key__c": "DL-08-R002"} and f["Finding_Key__c"].startswith("DL-08-R002-C-11")
    assert "attributes" in f and "." not in "".join(k for k in f if k != "attributes")


def test_security_flag_is_in_the_message(engine):
    r = run(engine, "DL-15")
    assert r["security_flag"] and "SECURITY FLAG" in r["message"] and r["outcome"] == "REVIEW"


# ---------------------------------------------------------------- extraction: replay, else live (DEC-72 A)


def changed_dl10() -> str:
    return (DEALS / "DL-10" / "contract.txt").read_text(encoding="utf-8").replace(
        "applied to the net fees", "applied to the net subscription fees", 1)


def test_changed_clause_without_live_llm_is_review_never_pass(engine):
    r = run(engine, "DL-10", changed_dl10(), live=None)
    assert r["outcome"] == "REVIEW" and "C-19" in r["failed_rules"]
    assert r["llm"]["sources"] == ["CL-UPL-01:live"] and "pipeline_error" in r["llm"]["review_reasons"]


def test_changed_clause_goes_to_the_live_model(engine):
    calls = []

    class Down(Provider):
        name, model = "mistral", "fake"

        def complete(self, messages, schema):
            calls.append(messages)
            raise ProviderError("503 from fake", retryable=False)

    r = run(engine, "DL-10", changed_dl10(), live=lambda: Down())
    assert len(calls) == 1 and r["outcome"] == "REVIEW"   # model down -> pipeline error -> a person looks


def test_unchanged_clause_never_calls_live(engine):
    def boom():
        raise AssertionError("live provider must not be built when the recording matches")
    assert run(engine, "DL-10", live=boom)["llm"]["sources"] == ["CL-UPL-01:replay"]


def test_replay_or_live_without_fixture(tmp_path):
    p = ReplayOrLive(tmp_path / "missing.json", None)
    assert p.source == "live" and p.estimate([]) == Decimal("0")
    with pytest.raises(ProviderError):
        p.complete([], {})


# ---------------------------------------------------------------- bad input and pipeline errors


@pytest.mark.parametrize("req, msg", [
    ({"deal_id": "QT-01", "contract_text": "x"}, "not a DL-nn"),
    ({"deal_id": "DL-99", "contract_text": "x"}, "no approved quote"),
    ({"deal_id": "DL-01", "contract_text": "  "}, "empty"),
])
def test_bad_requests(engine, req, msg):
    with pytest.raises(CheckError, match=msg):
        check(req, engine, ledger=no_spend(), live=None)


def test_pipeline_error_parks_as_review():
    r = pipeline_error({"deal_id": "DL-05", "run_no": 3, "content_version_id": "068X"}, "timeout", run_at="t")
    rec = r["check_body"]["records"][0]
    assert r["outcome"] == "REVIEW" and rec["Outcome__c"] == "REVIEW" and rec["Check_Key__c"] == "DL-05-R003"
    assert rec["Failed_Rules__c"] == "pipeline_error" and rec["Summary__c"].startswith("pipeline_error: timeout")
    assert rec["Contract_Version_Id__c"] == "068X" and r["findings_body"] is None


def test_opportunity_overlay_keeps_repo_fields():
    o = opportunity_from_sf({"deal_id": "DL-01", "quote_ref": "Q-1", "booked_arr": "1.00"},
                            {"Booked_ARR__c": 56380, "Term_Months__c": 24.0, "CloseDate": "2027-05-18"})
    assert o == {"deal_id": "DL-01", "quote_ref": "Q-1", "booked_arr": "56380.00", "term_months": 24,
                 "close_date": "2027-05-18"}


# ---------------------------------------------------------------- plan (DEC-67 A, DEC-70 A)


def link(opp: str, version: str, title: str = "Contract DL-xx") -> dict:
    return {"LinkedEntityId": opp, "ContentDocument": {"Title": title, "LatestPublishedVersionId": version}}


def checks(*pairs) -> dict:
    return {"totalSize": len(pairs), "records": [{"Check_Key__c": k, "Contract_Version_Id__c": v} for k, v in pairs]}


def test_plan_picks_unchecked_versions_only():
    opps = {"records": [
        sf_opp("DL-04", Contract_Checks__r=checks(("DL-04-R001", None))),                 # CSV import only
        sf_opp("DL-05", Contract_Checks__r=checks(("DL-05-R001", None), ("DL-05-R002", "068B"))),  # checked
        sf_opp("DL-07", Contract_Checks__r=checks(("DL-07-R001", None), ("DL-07-R002", "068A"))),  # new version
        sf_opp("DL-09"),                                                                  # no File
        sf_opp("DL-01", Booking_Status__c="Booked"),                                       # never re-checked
        sf_opp("DL-02", Booking_Status__c="Ready to Book"),
        sf_opp("DL-03", StageName="Negotiation"),
    ]}
    links = {"records": [link("006DL-04", "068C"), link("006DL-05", "068B"), link("006DL-07", "068D"),
                         link("006DL-07", "069Z", "Signed NDA"), link("006DL-01", "068E"), link("006DL-02", "068F"),
                         link("006DL-03", "068G")]}
    work = plan(opps, links)
    assert [(w["deal_id"], w["content_version_id"], w["run_no"]) for w in work] == [("DL-04", "068C", 2), ("DL-07", "068D", 3)]
    assert work[0]["opportunity"]["Deal_Id__c"] == "DL-04" and work[0]["opportunity_id"] == "006DL-04"


def test_plan_is_idempotent_and_handles_empty():
    assert plan({"records": []}, {"records": []}) == []
    assert plan(None, None) == []
    opps = {"records": [sf_opp("DL-04", Contract_Checks__r=checks(("DL-04-R002", "068C")))]}
    assert plan(opps, {"records": [link("006DL-04", "068C")]}) == []


def test_next_run_no():
    assert next_run_no([]) == 1 and next_run_no([None, "DL-01-R001", "DL-01-R004", "junk"]) == 5


# ---------------------------------------------------------------- HTTP app


def test_app_routes(engine):
    app = App(engine, live=None, use_default_live=False)
    assert app.handle("GET", "/health", None)[1]["ok"] is True
    status, body = app.handle("POST", "/plan", {"opportunities": {"records": []}, "links": {"records": []}})
    assert (status, body) == (200, {"work": []})
    assert app.handle("POST", "/check", {"deal_id": "DL-99", "contract_text": "x"})[0] == 400
    assert app.handle("POST", "/error", {"deal_id": "DL-04", "reason": "x"})[1]["outcome"] == "REVIEW"
    assert app.handle("POST", "/nope", {})[0] == 404


# ---------------------------------------------------------------- contract upload plan


def test_upload_plan(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("contract", encoding="utf-8")
    acts = upload_contracts.plan_uploads([("DL-01", f), ("DL-02", f), ("DL-99", f)], {"DL-01": "006A", "DL-02": "006B"},
                                         {"DL-02": "069B"}, new_version=False)
    assert [a["action"] for a in acts] == ["create", "skip", "missing"]
    assert acts[0]["body"]["FirstPublishLocationId"] == "006A" and acts[0]["body"]["Title"] == "Contract DL-01"
    nv = upload_contracts.plan_uploads([("DL-02", f)], {"DL-02": "006B"}, {"DL-02": "069B"}, new_version=True, reason="VAT")
    assert nv[0]["action"] == "new_version" and nv[0]["body"]["ContentDocumentId"] == "069B"
    assert "FirstPublishLocationId" not in nv[0]["body"] and nv[0]["body"]["ReasonForChange"] == "VAT"


def test_upload_title_matches_the_plan_filter():
    from dealdesk.pipeline.check import CONTRACT_TITLE
    assert CONTRACT_TITLE.search(upload_contracts.title("DL-07"))


# ---------------------------------------------------------------- the n8n workflow file


def wf() -> dict:
    return json.loads(WORKFLOW.read_text(encoding="utf-8"))


SECRET = re.compile(r"hooks\.slack\.com/services|xox[abp]-|sk-[A-Za-z0-9]{10}|Bearer [A-Za-z0-9]|"
                    r"[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9.-]+\.[a-z]{2,}|00D[A-Za-z0-9]{12}|"
                    r"\.my\.salesforce\.com|password", re.IGNORECASE)


def test_workflow_has_no_secrets_or_credentials():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert not SECRET.search(text), SECRET.search(text)
    assert all("credentials" not in n for n in wf()["nodes"])
    assert wf()["active"] is False


def test_workflow_graph_is_connected():
    w = wf()
    names = {n["name"] for n in w["nodes"]}
    assert len(names) == len(w["nodes"])
    targets = {t["node"] for src in w["connections"].values() for outs in src["main"] for t in outs}
    assert set(w["connections"]) <= names and targets <= names
    triggers = {n["name"] for n in w["nodes"] if n["type"].endswith(("scheduleTrigger", "manualTrigger"))}
    seen, todo = set(), list(triggers)
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        todo += [t["node"] for outs in w["connections"].get(cur, {"main": []})["main"] for t in outs]
    assert seen == names


def test_workflow_retries_and_dry_run():
    nodes = {n["name"]: n for n in wf()["nodes"]}
    chk = nodes["Check"]
    assert chk["retryOnFail"] and chk["maxTries"] == 3 and chk["onError"] == "continueErrorOutput"
    sched = nodes["Every 15 minutes"]["parameters"]["rule"]["interval"][0]
    assert sched == {"field": "minutes", "minutesInterval": 15}
    dry = wf()["connections"]["Dry run?"]["main"]
    assert [t["node"] for t in dry[0]] == ["Message"] and [t["node"] for t in dry[1]] == ["SF: save check"]


def _fields(obj: str) -> set[str]:
    return {p.name.split(".")[0] for p in (OBJECTS / obj / "fields").glob("*.field-meta.xml")}


def test_workflow_soql_names_exist_in_the_metadata():
    q = next(n for n in wf()["nodes"] if n["name"] == "SF: open Closed Won deals")
    soql = q["parameters"]["queryParameters"]["parameters"][0]["value"]
    for f in set(re.findall(r"\b(\w+__c)\b", soql)):
        assert f in _fields("Opportunity") | _fields("Contract_Check__c"), f
    rel = (OBJECTS / "Contract_Check__c" / "fields" / "Opportunity__c.field-meta.xml").read_text(encoding="utf-8")
    assert "<relationshipName>Contract_Checks</relationshipName>" in rel and "Contract_Checks__r" in soql
    assert "Contract_Version_Id__c" in _fields("Contract_Check__c")
    for status in re.findall(r"'([A-Za-z ]+)'", soql.split("IN (", 1)[1]):
        assert f"<fullName>{status}</fullName>" in (OBJECTS / "Opportunity" / "fields" / "Booking_Status__c.field-meta.xml").read_text(encoding="utf-8")


def test_compose_binds_localhost_and_reads_secrets_from_env():
    text = (REPO / "n8n" / "docker-compose.yml").read_text(encoding="utf-8")
    ports = re.findall(r'- "([^"]+:\d+:\d+)"', text)
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    assert "${N8N_ENCRYPTION_KEY:?" in text and "..:/app:ro" in text
    assert not SECRET.search(text.replace("SLACK_WEBHOOK_URL", ""))


def test_env_example_lists_dd009_variables_without_secret_values():
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    for var in ("N8N_ENCRYPTION_KEY", "SF_INSTANCE_URL", "DD_NOTIFY_EMAIL", "SLACK_WEBHOOK_URL"):
        assert re.search(rf"^{var}=\s*$", text, re.M), var
    assert re.search(r"^DD_DRY_RUN=true$", text, re.M) and re.search(r"^DD_LLM_LIVE=1$", text, re.M)
