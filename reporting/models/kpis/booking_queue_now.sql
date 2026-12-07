-- Queue age at the end of the data: deals in the booking queue, not yet booked, with days waiting.
-- "As of" = the latest booking event or check in each source.
with asof as (
    select source, max(ts)::date as as_of
    from (select source, event_at as ts from {{ ref('stg_booking_events') }}
          union all select source, run_at from {{ ref('stg_contract_checks') }}) t
    group by source
)
select
    b.source,
    a.as_of,
    b.deal_id,
    b.booking_status,
    a.as_of - (b.queue_entered_at at time zone 'UTC')::date as days_in_queue,
    b.booked_arr
from {{ ref('fct_bookings') }} b
join asof a using (source)
where not b.is_booked
