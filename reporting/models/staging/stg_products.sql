select sku, name as product_name, line_type, family, source
from {{ source('raw', 'product') }}
