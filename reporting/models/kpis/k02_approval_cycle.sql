-- K-02 Approval cycle time: business hours per approver step, against the A-08 target.
select
    submitted_month                               as month,
    role,
    coalesce(source, 'all')                       as source,
    count(*)                                      as decided_steps,
    max(target_hours)                             as target_hours,
    round(percentile_cont(0.5) within group (order by step_hours)::numeric, 1) as median_hours,
    round(avg(case when within_target then 1.0 else 0 end), 3) as share_within_target
from {{ ref('fct_approvals') }}
group by grouping sets ((submitted_month, role, source), (submitted_month, role))
