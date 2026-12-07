select
    quote_id,
    nullif(opportunity_id, '')                 as opportunity_id,
    nullif(account_id, '')                     as account_id,
    nullif(quote_key, '')                      as quote_key,
    quote_number,
    status,
    nullif(quote_date, '')::date               as quote_date,
    nullif(created_at, '')::timestamptz        as created_at,
    nullif(deal_type, '')                      as deal_type,
    nullif(segment, '')                        as segment,
    nullif(term_months, '')::numeric::int      as term_months,
    nullif(payment_terms_days, '')::numeric::int as payment_terms_days,
    nullif(required_approvers, '')             as required_approvers,
    nullif(approval_reasons, '')               as approval_reasons,
    nullif(blocking_rule, '')                  as blocking_rule,
    source
from {{ source('raw', 'quote') }}
