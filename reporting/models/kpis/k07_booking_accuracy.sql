-- K-07 Booking accuracy: booked deals with zero corrections within 90 days / booked deals.
-- A correction is a Booking Event that takes a deal out of Booked. Deals booked less than 90 days
-- before the data ends are still inside their window (window_complete = false).
select
    booking_month                                 as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as booked_deals,
    count(*) filter (where corrections_90d = 0)   as booked_without_correction,
    round(count(*) filter (where corrections_90d = 0)::numeric / nullif(count(*), 0), 3) as booking_accuracy,
    bool_and(booking_date + 90 <= (select max(booking_date) from {{ ref('fct_bookings') }})) as window_complete
from {{ ref('fct_bookings') }}
where is_booked or corrections_90d > 0
group by grouping sets ((booking_month, source), (booking_month))
