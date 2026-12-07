-- K-01 Quote turnaround time: business hours from submission for review to final approval
-- (0 if no approval needed). Median and P90. Approved quotes only.
select
    quote_month                                   as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as approved_quotes,
    round(percentile_cont(0.5) within group (order by turnaround_hours)::numeric, 1) as median_hours,
    round(percentile_cont(0.9) within group (order by turnaround_hours)::numeric, 1) as p90_hours
from {{ ref('fct_quotes') }}
where status = 'Approved'
group by grouping sets ((quote_month, source), (quote_month))
