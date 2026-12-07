-- One row per KPI and source over the whole period: the headline numbers for the dashboard and memo.
with q as (select * from {{ ref('fct_quotes') }}),
     a as (select * from {{ ref('fct_approvals') }}),
     b as (select * from {{ ref('fct_bookings') }}),
     src as (select 'all' as source union all select distinct source from q)
select src.source, kpi, label, value, unit, basis
from src
cross join lateral (
    select 'K-01' as kpi, 'Quote turnaround, median' as label,
           (select percentile_cont(0.5) within group (order by turnaround_hours) from q
             where status = 'Approved' and src.source in ('all', q.source))::numeric as value,
           'business hours' as unit,
           (select count(*) from q where status = 'Approved' and src.source in ('all', q.source)) as basis
    union all
    select 'K-01', 'Quote turnaround, P90',
           (select percentile_cont(0.9) within group (order by turnaround_hours) from q
             where status = 'Approved' and src.source in ('all', q.source))::numeric,
           'business hours',
           (select count(*) from q where status = 'Approved' and src.source in ('all', q.source))
    union all
    select 'K-02', 'Approver steps within A-08 target',
           (select avg(case when within_target then 1.0 else 0 end) from a where src.source in ('all', a.source)),
           'share', (select count(*) from a where src.source in ('all', a.source))
    union all
    select 'K-03', 'First-pass approval rate',
           (select avg(case when approved_first_pass then 1.0 else 0 end) from q
             where is_submitted and src.source in ('all', q.source)),
           'share', (select count(*) from q where is_submitted and src.source in ('all', q.source))
    union all
    select 'K-04', 'Non-standard deal rate',
           (select avg(case when has_non_standard_term then 1.0 else 0 end) from q
             where is_submitted and src.source in ('all', q.source)),
           'share', (select count(*) from q where is_submitted and src.source in ('all', q.source))
    union all
    select 'K-05', 'Weighted subscription discount',
           (select 1 - sum(subscription_net) / nullif(sum(subscription_list), 0) from q
             where is_submitted and src.source in ('all', q.source)),
           'share', (select count(*) from q where is_submitted and src.source in ('all', q.source))
    union all
    select 'K-06', 'First contract check PASS',
           (select avg(case when first_check_outcome = 'PASS' then 1.0 else 0 end) from b
             where first_check_outcome is not null and src.source in ('all', b.source)),
           'share', (select count(*) from b where first_check_outcome is not null and src.source in ('all', b.source))
    union all
    select 'K-07', 'Booking accuracy (no correction in 90 days)',
           (select avg(case when corrections_90d = 0 then 1.0 else 0 end) from b
             where (is_booked or corrections_90d > 0) and src.source in ('all', b.source)),
           'share', (select count(*) from b where (is_booked or corrections_90d > 0) and src.source in ('all', b.source))
    union all
    select 'K-08', 'Days to book, median',
           (select percentile_cont(0.5) within group (order by days_to_book) from b
             where booking_date is not null and src.source in ('all', b.source))::numeric,
           'calendar days', (select count(*) from b where booking_date is not null and src.source in ('all', b.source))
) k
