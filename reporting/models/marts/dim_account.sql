select account_id, account_ref, account_name, country, is_academic, source
from {{ ref('stg_accounts') }}
