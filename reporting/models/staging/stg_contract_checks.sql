select
    check_id,
    check_key,
    opportunity_id,
    outcome,
    nullif(run_at, '')::timestamptz      as run_at,
    is_latest = 'true'                   as is_latest,
    is_cleared = 'true'                  as is_cleared,
    nullif(cleared_at, '')::timestamptz  as cleared_at,
    nullif(failed_rules, '')             as failed_rules,
    source
from {{ source('raw', 'contract_check') }}
