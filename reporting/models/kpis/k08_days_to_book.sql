-- K-08 Days to book (rules v1.7, DEC-66 A): calendar days from the Closed Won stamp
-- (Queue_Entered_At, UTC date) to the booking date, booked deals. Median.
select
    booking_month                                 as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as booked_deals,
    percentile_cont(0.5) within group (order by days_to_book) as median_days,
    max(days_to_book)                             as max_days
from {{ ref('fct_bookings') }}
where booking_date is not null
group by grouping sets ((booking_month, source), (booking_month))
