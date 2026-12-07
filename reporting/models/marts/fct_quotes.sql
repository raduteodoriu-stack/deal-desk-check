-- One row per quote. Submitted = valid and sent for review (or auto-approved: no approvers needed).
with appr as (
    select quote_id,
           min(submitted_at)                                    as first_submitted_at,
           max(decided_at) filter (where status = 'Approved')   as last_approved_at,
           bool_or(status = 'Rejected')                         as was_rejected,
           count(*)                                             as approval_rows
    from {{ ref('stg_quote_approvals') }}
    group by quote_id
),
lines as (
    select quote_id,
           sum(applicable_list * quantity) filter (where family in ('platform', 'support') and not is_bonus) as sub_list,
           sum(net_amount)                 filter (where family in ('platform', 'support') and not is_bonus) as sub_net
    from {{ ref('stg_quote_lines') }}
    group by quote_id
)
select
    q.quote_id,
    q.quote_key,
    q.opportunity_id,
    q.account_id,
    q.status,
    q.segment,
    q.deal_type,
    q.created_at,
    date_trunc('month', coalesce(appr.first_submitted_at, q.created_at) at time zone 'Europe/Madrid')::date as quote_month,
    q.blocking_rule,
    q.blocking_rule is null                                         as is_valid,
    q.blocking_rule is null and q.status in ('In Review', 'Approved', 'Rejected', 'Presented', 'Accepted')
                                                                    as is_submitted,
    coalesce(appr.approval_rows, 0) > 0                             as needed_approval,
    appr.first_submitted_at,
    case when q.status = 'Approved' then appr.last_approved_at end  as final_approved_at,
    -- K-01: business hours from first submission to final approval; 0 when no approval was needed
    case when q.status = 'Approved' and coalesce(appr.approval_rows, 0) = 0 then 0
         when q.status = 'Approved'
         then round({{ business_hours('appr.first_submitted_at', 'appr.last_approved_at') }}::numeric, 2)
    end                                                             as turnaround_hours,
    q.status = 'Approved' and not coalesce(appr.was_rejected, false) as approved_first_pass,
    coalesce(q.approval_reasons ~ 'N-[0-9]{2}', false)              as has_non_standard_term,
    (select string_agg(distinct m[1], ';' order by m[1])
       from regexp_matches(coalesce(q.approval_reasons, ''), '(N-[0-9]{2})', 'g') as m) as n_rules,
    lines.sub_list                                                  as subscription_list,
    lines.sub_net                                                   as subscription_net,
    q.source
from {{ ref('stg_quotes') }} q
left join appr  using (quote_id)
left join lines using (quote_id)
