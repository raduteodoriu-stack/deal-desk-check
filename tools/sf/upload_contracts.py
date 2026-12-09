"""DD-009 (DEC-70 A): put the signed contracts on their Opportunities as Salesforce Files.

    python tools/sf/upload_contracts.py --target-org dd-dev --dry-run          # show what would happen
    python tools/sf/upload_contracts.py --target-org dd-dev                    # the 15 DL contracts
    python tools/sf/upload_contracts.py --target-org dd-dev --deal DL-07 \
        --file tests/pipeline/DL-07_contract_v2.txt --reason "VAT ID corrected"  # a corrected contract

One File per deal, titled "Contract DL-nn". A deal that already has its File is skipped, unless
--file is given: then the file is uploaded as a NEW VERSION of the same File (ContentVersion with the
File's ContentDocumentId), which is what the n8n workflow picks up on its next poll.

Uses only the sf CLI you are already logged in with (`sf data query`, `sf api request rest`).
Synthetic contracts only (DD-006). No credentials are read or written here.
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEALS = ROOT / "tests" / "deals"
API = "v62.0"


def title(deal_id: str) -> str:
    return f"Contract {deal_id}"


def plan_uploads(deals: list[tuple[str, Path]], opp_ids: dict[str, str], existing: dict[str, str], *,
                 new_version: bool, reason: str = "") -> list[dict[str, Any]]:
    """Pure. deals: (deal ID, file). opp_ids: deal ID -> Opportunity Id. existing: deal ID -> ContentDocumentId.

    Returns one action per deal: create, new_version, skip (File exists) or missing (no Opportunity)."""
    out = []
    for deal_id, path in deals:
        if deal_id not in opp_ids:
            out.append({"deal_id": deal_id, "action": "missing", "file": str(path)})
            continue
        doc = existing.get(deal_id)
        if doc and not new_version:
            out.append({"deal_id": deal_id, "action": "skip", "file": str(path), "content_document_id": doc})
            continue
        body: dict[str, Any] = {"Title": title(deal_id), "PathOnClient": f"{deal_id}_contract.txt",
                                "VersionData": base64.b64encode(path.read_bytes()).decode("ascii")}
        if doc:
            body["ContentDocumentId"] = doc
            body["ReasonForChange"] = reason or "Corrected contract"
            action = "new_version"
        else:
            body["FirstPublishLocationId"] = opp_ids[deal_id]
            action = "create"
        out.append({"deal_id": deal_id, "action": action, "file": str(path), "body": body})
    return out


def _sf(args: list[str], json_flag: bool = True) -> dict[str, Any]:
    res = subprocess.run(["sf", *args] + (["--json"] if json_flag else []), capture_output=True, text=True)
    try:
        data = json.loads(res.stdout or "{}")
    except json.JSONDecodeError:
        data = {}
    if res.returncode != 0:
        raise SystemExit(f"sf {' '.join(args[:3])} failed: {data.get('message') or res.stderr.strip()}")
    return data


def query(org: str, soql: str) -> list[dict[str, Any]]:
    return _sf(["data", "query", "--target-org", org, "--query", soql])["result"]["records"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--target-org", required=True)
    ap.add_argument("--deal", help="one deal, e.g. DL-07 (default: every deal under tests/deals)")
    ap.add_argument("--file", type=Path, help="upload this file as a new version of the deal's contract File")
    ap.add_argument("--reason", default="", help="ReasonForChange on a new version")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.file and not a.deal:
        ap.error("--file needs --deal")
    if a.deal:
        deals = [(a.deal, a.file or DEALS / a.deal / "contract.txt")]
    else:
        deals = [(d.name, d / "contract.txt") for d in sorted(DEALS.glob("DL-*"))]
    for _, p in deals:
        if not p.exists():
            ap.error(f"no file {p}")
    ids = ", ".join(f"'{d}'" for d, _ in deals)
    opps = {r["Deal_Id__c"]: r["Id"] for r in query(a.target_org,
            f"SELECT Id, Deal_Id__c FROM Opportunity WHERE Deal_Id__c IN ({ids})")}
    existing: dict[str, str] = {}
    if opps:
        by_id = {v: k for k, v in opps.items()}
        in_ids = ", ".join(f"'{i}'" for i in opps.values())
        for r in query(a.target_org, "SELECT LinkedEntityId, ContentDocumentId, ContentDocument.Title "
                       f"FROM ContentDocumentLink WHERE LinkedEntityId IN ({in_ids})"):
            if (r.get("ContentDocument") or {}).get("Title") == title(by_id[r["LinkedEntityId"]]):
                existing[by_id[r["LinkedEntityId"]]] = r["ContentDocumentId"]
    actions = plan_uploads(deals, opps, existing, new_version=a.file is not None, reason=a.reason)
    failed = 0
    for act in actions:
        line = f"{act['deal_id']}: {act['action']} {act['file']}"
        if act["action"] not in ("create", "new_version") or a.dry_run:
            print(line + (" (dry run)" if a.dry_run and "body" in act else ""))
            failed += act["action"] == "missing"
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(act["body"], fh)
        try:
            # prints the REST response body ({"id": "068...", "success": true, ...}); no --json flag
            r = _sf(["api", "request", "rest", f"services/data/{API}/sobjects/ContentVersion",
                     "--method", "POST", "--body", f"@{fh.name}", "--target-org", a.target_org], json_flag=False)
        finally:
            Path(fh.name).unlink(missing_ok=True)
        print(f"{line} -> ContentVersion {r.get('id', '?')}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
