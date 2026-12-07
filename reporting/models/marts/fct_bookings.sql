-- One row per Closed Won opportunity (entered the booking queue). K-06, K-07, K-08 and the reconciliation.
with first_check as (
    select distinct on (opportunity_id) opportunity_id, outcome as first_check_outcome, run_at as first_check_at
    from {{ ref('stg_contract_checks') }}
    order by opportunity_id, run_at, check_id
),
booked_at as (
    select opportunity_id, min(event_at) as first_booked_at
    from {{ ref('stg_booking_events') }}
    where to_status = 'Booked'
    group by opportunity_id
),
corrections as (  -- K-07: a booked deal taken out of Booked within 90 days
    select e.opportunity_id, count(*) as corrections_90d
    from {{ ref('stg_booking_events') }} e
    join booked_at b using (opportunity_id)
    where e.from_status = 'Booked' and e.event_at <= b.first_booked_at + interval '90 days'
    group by e.opportunity_id
),
send_backs as (
    select opportunity_id, count(*) as send_backs
    from {{ ref('stg_booking_events') }}
    where to_status = 'Sent Back'
    group by opportunity_id
)
select
    o.opportunity_id,
    o.deal_id,
    o.account_id,
    o.booking_status,
    o.booking_status = 'Booked'                                    as is_booked,
    o.close_date,
    o.queue_entered_at,
    o.booking_date,
    date_trunc('month', o.booking_date)::date                      as booking_month,
    date_trunc('month', o.queue_entered_at at time zone 'UTC')::date as queue_month,
    -- K-08 (rules v1.7, DEC-66 A): calendar days from the Closed Won stamp (UTC date) to booking date
    case when o.booking_date is not null
         then o.booking_date - (o.queue_entered_at at time zone 'UTC')::date end as days_to_book,
    fc.first_check_outcome,
    fc.first_check_at,
    coalesce(sb.send_backs, 0)                                     as send_backs,
    coalesce(c.corrections_90d, 0)                                 as corrections_90d,
    o.booked_arr,
    o.acv,
    o.tcv,
    o.concession_value,
    o.arr_y1, o.arr_y2, o.arr_y3, o.arr_y4,
    o.source
from {{ ref('stg_opportunities') }} o
left join first_check fc using (opportunity_id)
left join corrections c  using (opportunity_id)
left join send_backs  sb using (opportunity_id)
where o.stage = 'Closed Won' and o.queue_entered_at is not null
