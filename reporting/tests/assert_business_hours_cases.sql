-- Business hours pinned to hand-worked cases (same cases as tests/test_analytics.py for bizhours.py).
with cases(name, a, b, expected) as (values
    ('same day 10:00-12:30 Madrid',   timestamptz '2026-03-10 09:00+00', timestamptz '2026-03-10 11:30+00', 2.5),
    ('Thu 17:00 to Mon 11:00 over Good Friday', timestamptz '2026-04-02 15:00+00', timestamptz '2026-04-06 09:00+00', 3.0),
    ('Fri 16:00 to Mon 10:00 (weekend)', timestamptz '2026-03-13 15:00+00', timestamptz '2026-03-16 09:00+00', 3.0),
    ('before opening to after close',  timestamptz '2026-03-10 05:00+00', timestamptz '2026-03-10 20:00+00', 9.0),
    ('summer time (UTC+2) 09:00-18:00', timestamptz '2026-07-07 07:00+00', timestamptz '2026-07-07 16:00+00', 9.0)
)
select name, expected, {{ business_hours('a', 'b') }} as got
from cases
where abs({{ business_hours('a', 'b') }} - expected) > 0.001
