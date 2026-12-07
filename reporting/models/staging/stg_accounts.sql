select account_id, account_ref, name as account_name, nullif(country, '') as country,
       academic_verified = 'true' as is_academic, source
from {{ source('raw', 'account') }}
