"""DD-011 (DEC-63 A): extract the deal desk objects from Salesforce into CSV files for the raw schema.

One SOQL query per raw table (tools/analytics/schema.py), run with the sf CLI, flattened to one CSV
per table in out/analytics/raw/ (git-ignored: it is org data, regenerated per run). load_raw.py then
loads them into Postgres, and dbt builds everything else.

    python tools/analytics/extract_sf.py --target-org dd-dev
    python tools/analytics/extract_sf.py --replay-dir tests/fixtures/analytics/sf   # offline
    python tools/analytics/extract_sf.py --print-soql

--replay-dir reads <table>.json files holding what `sf data query --json` returned, so tests and
offline runs replay a saved query. Synthetic data only; no contacts are extracted.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.analytics.schema import RAW, columns, soql  # noqa: E402

OUT = ROOT / "out" / "analytics" / "raw"
SOURCE = "salesforce"


def sf_query(query: str, target_org: str) -> dict:
    cmd = ["sf", "data", "query", "--query", query, "--target-org", target_org, "--json"]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    data = json.loads(done.stdout or "{}")
    if done.returncode != 0 or data.get("status") != 0:
        raise SystemExit(f"sf data query failed: {data.get('message') or done.stderr.strip()}")
    return data


def value(rec: dict, path: str) -> str:
    for part in path.split("."):
        rec = (rec or {}).get(part) if isinstance(rec, dict) else None
    if rec is None:
        return ""
    if isinstance(rec, bool):
        return "true" if rec else "false"
    return str(rec)


def flatten(table: str, query_result: dict) -> list[dict]:
    fields = RAW[table]["fields"]
    records = (query_result.get("result") or {}).get("records") or []
    rows = [{col: value(rec, path) for col, path in fields.items()} for rec in records]
    for r in rows:
        r["source"] = SOURCE
    return rows


def write(table: str, rows: list[dict], out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{table}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns(table), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-org", default="dd-dev")
    ap.add_argument("--replay-dir", type=Path, help="read <table>.json query results instead of the org")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--print-soql", action="store_true")
    args = ap.parse_args(argv)
    if args.print_soql:
        for t in RAW:
            print(f"{t}: {soql(t)}")
        return 0
    for t in RAW:
        if args.replay_dir:
            data = json.loads((args.replay_dir / f"{t}.json").read_text(encoding="utf-8"))
        else:
            data = sf_query(soql(t), args.target_org)
        rows = flatten(t, data)
        path = write(t, rows, args.out)
        print(f"{t:15s} {len(rows):5d} rows -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
