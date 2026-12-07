-- K-06 Contract check outcome mix: % PASS / REVIEW / BLOCK on the first run, by month the deal entered the queue.
select
    queue_month                                   as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as first_checks,
    round(avg(case when first_check_outcome = 'PASS'   then 1.0 else 0 end), 3) as pass_share,
    round(avg(case when first_check_outcome = 'REVIEW' then 1.0 else 0 end), 3) as review_share,
    round(avg(case when first_check_outcome = 'BLOCK'  then 1.0 else 0 end), 3) as block_share
from {{ ref('fct_bookings') }}
where first_check_outcome is not null
group by grouping sets ((queue_month, source), (queue_month))
