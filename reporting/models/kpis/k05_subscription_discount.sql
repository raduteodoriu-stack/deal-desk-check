-- K-05 Weighted subscription discount: 1 - sum(net) / sum(applicable list) on platform and support lines.
select
    quote_month                                   as month,
    coalesce(source, 'all')                       as source,
    count(*)                                      as submitted_quotes,
    sum(subscription_list)                        as subscription_list,
    sum(subscription_net)                         as subscription_net,
    round(1 - sum(subscription_net) / nullif(sum(subscription_list), 0), 4) as weighted_discount
from {{ ref('fct_quotes') }}
where is_submitted
group by grouping sets ((quote_month, source), (quote_month))
