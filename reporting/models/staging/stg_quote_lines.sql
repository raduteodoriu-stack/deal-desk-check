select
    line_id,
    quote_id,
    nullif(line_no, '')::numeric::int             as line_no,
    sku,
    nullif(family, '')                            as family,
    nullif(line_kind, '')                         as line_kind,
    nullif(contract_year, '')::numeric::int       as contract_year,
    nullif(quantity, '')::numeric                 as quantity,
    nullif(list_price, '')::numeric(14, 2)        as list_price,
    nullif(applicable_list, '')::numeric(14, 2)   as applicable_list,
    coalesce(nullif(discount_pct, '')::numeric, 0) as discount_pct,
    nullif(net_amount, '')::numeric(14, 2)        as net_amount,
    bonus = 'true'                                as is_bonus,
    coalesce(nullif(free_months, '')::numeric::int, 0) as free_months,
    source
from {{ source('raw', 'quote_line') }}
