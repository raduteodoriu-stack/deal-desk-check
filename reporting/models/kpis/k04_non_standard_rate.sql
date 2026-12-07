-- K-04 Non-standard deal rate: quotes triggering at least one N-rule / quotes submitted.
select
    quote_month                                   as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as submitted_quotes,
    count(*) filter (where has_non_standard_term) as non_standard_quotes,
    round(count(*) filter (where has_non_standard_term)::numeric / nullif(count(*), 0), 3) as non_standard_rate
from {{ ref('fct_quotes') }}
where is_submitted
group by grouping sets ((quote_month, source), (quote_month))
