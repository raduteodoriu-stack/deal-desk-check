-- K-03 First-pass approval rate: quotes approved without being sent back / quotes submitted.
select
    quote_month                                   as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as submitted_quotes,
    count(*) filter (where approved_first_pass)   as approved_first_pass,
    round(count(*) filter (where approved_first_pass)::numeric / nullif(count(*), 0), 3) as first_pass_rate
from {{ ref('fct_quotes') }}
where is_submitted
group by grouping sets ((quote_month, source), (quote_month))
