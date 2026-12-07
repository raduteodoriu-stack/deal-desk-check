{#
  Business hours between two timestamptz values (DD-002 section 9): Mon-Fri 09:00-18:00 Europe/Madrid,
  minus the Spanish national holidays in rules (seed es_holidays). Same measure as
  tools/analytics/bizhours.py; tests/assert_business_hours_cases.sql pins known cases.
#}
{% macro business_hours(start_ts, end_ts) -%}
(
    select coalesce(sum(greatest(0, extract(epoch from
               least(({{ end_ts }}) at time zone 'Europe/Madrid', d.date_day + time '18:00')
             - greatest(({{ start_ts }}) at time zone 'Europe/Madrid', d.date_day + time '09:00')
           ))), 0) / 3600.0
    from {{ ref('dim_date') }} d
    where d.is_business_day
      and d.date_day between (({{ start_ts }}) at time zone 'Europe/Madrid')::date
                         and (({{ end_ts }}) at time zone 'Europe/Madrid')::date
)
{%- endmacro %}
