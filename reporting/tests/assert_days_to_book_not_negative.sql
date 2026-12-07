-- K-08 (rules v1.7) can't be negative: a deal is booked on or after the day it went Closed Won.
select opportunity_id, deal_id, queue_entered_at, booking_date, days_to_book
from {{ ref('fct_bookings') }}
where days_to_book < 0
