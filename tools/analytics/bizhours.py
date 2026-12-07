"""Business hours per DD-002 section 9: Mon-Fri 09:00-18:00 Europe/Madrid, minus the Spanish national
holidays in the rules JSON (business_hours.holiday_dates). Used by gen_history.py to place approval
decisions; the dbt model int_business_hours computes the same measure in SQL (tested against this).
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
UTC = dt.timezone.utc
START, END = dt.time(9, 0), dt.time(18, 0)
DAY_HOURS = 9


class Calendar:
    def __init__(self, holidays: set[dt.date]):
        self.holidays = holidays

    @classmethod
    def from_rules(cls, raw_rules: dict) -> "Calendar":
        return cls({dt.date.fromisoformat(h["date"]) for h in raw_rules["business_hours"]["holiday_dates"]})

    def is_business_day(self, d: dt.date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def hours_between(self, a: dt.datetime, b: dt.datetime) -> float:
        """Business hours between two aware datetimes (0 if b <= a)."""
        if b <= a:
            return 0.0
        a, b = a.astimezone(MADRID), b.astimezone(MADRID)
        total = 0.0
        d = a.date()
        while d <= b.date():
            if self.is_business_day(d):
                lo = max(a, dt.datetime.combine(d, START, MADRID))
                hi = min(b, dt.datetime.combine(d, END, MADRID))
                if hi > lo:
                    total += (hi - lo).total_seconds() / 3600
            d += dt.timedelta(days=1)
        return round(total, 4)

    def add_hours(self, a: dt.datetime, hours: float) -> dt.datetime:
        """The moment `hours` business hours after a (a moved to the next business opening first)."""
        t = a.astimezone(MADRID)
        left = hours
        while True:
            d = t.date()
            open_, close = dt.datetime.combine(d, START, MADRID), dt.datetime.combine(d, END, MADRID)
            if not self.is_business_day(d) or t >= close:
                t = dt.datetime.combine(d + dt.timedelta(days=1), START, MADRID)
                continue
            if t < open_:
                t = open_
            room = (close - t).total_seconds() / 3600
            if left <= room:
                return (t + dt.timedelta(hours=left)).astimezone(UTC)
            left -= room
            t = dt.datetime.combine(d + dt.timedelta(days=1), START, MADRID)

    def next_open(self, a: dt.datetime) -> dt.datetime:
        return self.add_hours(a, 0)
