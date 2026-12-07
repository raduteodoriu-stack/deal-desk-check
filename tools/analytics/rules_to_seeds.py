"""DD-011: write the dbt seed reporting/seeds/es_holidays.csv from the rules JSON.

The holiday dates live in the rules (business_hours.holiday_dates, DEC-48); the seed is a copy so
dbt can compute business hours. A test fails if the seed and the rules drift apart.

    python tools/analytics/rules_to_seeds.py
"""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "rules" / "deal_desk_rules_v1.7.json"
SEED = ROOT / "reporting" / "seeds" / "es_holidays.csv"


def seed_text(rules_path: Path = RULES) -> str:
    raw = json.loads(rules_path.read_text(encoding="utf-8"))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["holiday_date", "name", "rules_version"])
    for h in sorted(raw["business_hours"]["holiday_dates"], key=lambda h: h["date"]):
        w.writerow([h["date"], h["name"], raw["rules_version"]])
    return buf.getvalue()


def main() -> int:
    SEED.parent.mkdir(parents=True, exist_ok=True)
    SEED.write_text(seed_text(), encoding="utf-8")
    print(f"wrote {SEED.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
