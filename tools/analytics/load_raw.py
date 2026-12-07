"""DD-011 (DEC-63 A): load the raw CSVs into Postgres schema `raw`, one table per Salesforce object.

Both sources go into the same tables, told apart by the `source` column: Salesforce rows from
extract_sf.py (out/analytics/raw/) and the generated history (data/analytics/history/, DEC-64 A).
A load replaces the rows of the sources it loads and leaves the others, so it can be re-run.

Connection from environment variables (defaults match reporting/docker/docker-compose.yml):
DD_PG_HOST (localhost), DD_PG_PORT (5432), DD_PG_DB (dealdesk), DD_PG_USER (dealdesk), DD_PG_PASSWORD
(required, from .env; never committed).

    python tools/analytics/load_raw.py                 # both sources
    python tools/analytics/load_raw.py --only salesforce
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.analytics.schema import RAW, columns  # noqa: E402

DIRS = {"salesforce": ROOT / "out" / "analytics" / "raw",
        "synthetic_history": ROOT / "data" / "analytics" / "history"}


def ddl(table: str) -> str:
    cols = ", ".join(f'"{c}" text' for c in columns(table))
    return f"create table if not exists raw.{table} ({cols})"


def connect():
    import psycopg2  # installed with dbt-postgres
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    pw = os.environ.get("DD_PG_PASSWORD")
    if pw is None:
        raise SystemExit("DD_PG_PASSWORD is not set (put it in .env; see .env.example)")
    return psycopg2.connect(host=os.environ.get("DD_PG_HOST", "localhost"),
                            port=int(os.environ.get("DD_PG_PORT", "5432")),
                            dbname=os.environ.get("DD_PG_DB", "dealdesk"),
                            user=os.environ.get("DD_PG_USER", "dealdesk"), password=pw)


def check_header(path: Path, table: str) -> None:
    with path.open(encoding="utf-8") as f:
        header = next(csv.reader(f))
    if header != columns(table):
        raise SystemExit(f"{path}: columns {header} do not match raw.{table} {columns(table)}")


def load(conn, sources: list[str], dirs: dict[str, Path] = DIRS) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    with conn, conn.cursor() as cur:
        cur.execute("create schema if not exists raw")
        for table in RAW:
            cur.execute(ddl(table))
            for src in sources:
                path = dirs[src] / f"{table}.csv"
                if not path.exists():
                    raise SystemExit(f"missing {path} (run extract_sf.py / gen_history.py first)")
                check_header(path, table)
                cur.execute(f"delete from raw.{table} where source = %s", (src,))
                with path.open(encoding="utf-8") as f:
                    cur.copy_expert(f"copy raw.{table} from stdin with (format csv, header true)", f)
                cur.execute(f"select count(*) from raw.{table} where source = %s", (src,))
                counts[(table, src)] = cur.fetchone()[0]
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=list(DIRS), help="load one source only")
    args = ap.parse_args(argv)
    sources = [args.only] if args.only else list(DIRS)
    conn = connect()
    try:
        for (table, src), n in load(conn, sources).items():
            print(f"raw.{table:15s} {src:18s} {n:5d} rows")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
