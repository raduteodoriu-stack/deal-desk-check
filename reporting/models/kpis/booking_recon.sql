-- DEC-62 / DD-011: the dbt leg of the booking reconciliation. Salesforce rows only, per booking month.
-- tools/sf/booking_export.py --pg compares these totals with the Salesforce aggregate, the Finance
-- export and the DD-004 engine (fourth column of reports/booking_recon_<period>.md).
select
    to_char(booking_month, 'YYYY-MM')   as period,
    count(*)                            as deals,
    sum(booked_arr)                     as booked_arr,
    sum(tcv)                            as tcv
from {{ ref('fct_bookings') }}
where is_booked and source = '{{ var("sf_source") }}'
group by booking_month
