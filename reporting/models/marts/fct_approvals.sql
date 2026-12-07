-- One row per approver step (Quote_Approval__c). Business hours per DD-002 section 9; target per A-08.
select
    a.approval_id,
    a.quote_id,
    a.role,
    a.status,
    a.submitted_at,
    a.decided_at,
    date_trunc('month', a.submitted_at at time zone 'Europe/Madrid')::date as submitted_month,
    a.target_business_days,
    a.target_business_days * {{ var('hours_per_business_day') }}        as target_hours,
    case when a.decided_at is not null
         then round({{ business_hours('a.submitted_at', 'a.decided_at') }}::numeric, 2) end as step_hours,
    case when a.decided_at is not null
         then {{ business_hours('a.submitted_at', 'a.decided_at') }}
              <= a.target_business_days * {{ var('hours_per_business_day') }} end as within_target,
    a.source
from {{ ref('stg_quote_approvals') }} a
where a.status in ('Approved', 'Rejected')
