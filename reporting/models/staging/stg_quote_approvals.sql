select
    approval_id,
    quote_id,
    role,
    nullif(rules, '')                           as rules,
    status,
    nullif(submitted_at, '')::timestamptz       as submitted_at,
    nullif(decided_at, '')::timestamptz         as decided_at,
    nullif(target_business_days, '')::numeric   as target_business_days,
    source
from {{ source('raw', 'quote_approval') }}
