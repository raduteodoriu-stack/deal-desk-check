-- One row per SKU; the Salesforce product wins over the history copy of the same price book.
select distinct on (sku) sku, product_name, line_type, family
from {{ ref('stg_products') }}
order by sku, case when source = '{{ var("sf_source") }}' then 0 else 1 end
