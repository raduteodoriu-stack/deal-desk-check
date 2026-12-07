-- One row per day; business day = Mon-Fri and not an ES national holiday (rules, DD-002 section 9).
select
    d::date                                          as date_day,
    date_trunc('month', d)::date                     as month_start,
    extract(isodow from d)::int                      as iso_weekday,
    extract(isodow from d) < 6 and h.holiday_date is null as is_business_day,
    h.name                                           as holiday_name
from generate_series(date '2025-01-01', date '2028-12-31', interval '1 day') as g(d)
left join {{ ref('es_holidays') }} h on h.holiday_date = g.d::date
