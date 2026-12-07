select
    event_id,
    opportunity_id,
    nullif(from_status, '')               as from_status,
    to_status,
    nullif(reason_code, '')               as reason_code,
    nullif(check_outcome, '')             as check_outcome,
    nullif(booked_arr, '')::numeric(14, 2) as booked_arr,
    nullif(event_at, '')::timestamptz     as event_at,
    source
from {{ source('raw', 'booking_event') }}
