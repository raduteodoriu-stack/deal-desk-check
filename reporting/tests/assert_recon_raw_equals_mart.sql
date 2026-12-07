-- Reconciliation inside the warehouse: Salesforce Booked deals in raw = the dbt booking_recon mart,
-- by count and to the cent on Booked ARR and TCV. Any returned row fails the build.
with raw_side as (
    select count(*) as deals,
           coalesce(sum(nullif(booked_arr, '')::numeric(14, 2)), 0) as booked_arr,
           coalesce(sum(nullif(tcv, '')::numeric(14, 2)), 0)        as tcv
    from {{ source('raw', 'opportunity') }}
    where source = '{{ var("sf_source") }}' and booking_status = 'Booked'
),
mart_side as (
    select coalesce(sum(deals), 0) as deals, coalesce(sum(booked_arr), 0) as booked_arr,
           coalesce(sum(tcv), 0) as tcv
    from {{ ref('booking_recon') }}
)
select r.*, m.deals as mart_deals, m.booked_arr as mart_booked_arr, m.tcv as mart_tcv
from raw_side r cross join mart_side m
where r.deals <> m.deals or r.booked_arr <> m.booked_arr or r.tcv <> m.tcv
