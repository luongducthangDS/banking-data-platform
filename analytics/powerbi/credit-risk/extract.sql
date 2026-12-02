-- One row per anonymized loan. Any same-day transaction is excluded because its time is unknown.
with penalties as (
    select cast(account_id as integer) as account_id, min(cast(date as integer)) as first_penalty
    from transactions
    where trim(k_symbol) = 'SANKC. UROK'
    group by 1
)
select
    row_number() over (order by cast(l.loan_id as integer)) as LoanKey,
    cast(l.date as integer) // 10000 + 1900 as GrantYear,
    case
        when cast(l.amount as integer) < 50000 then 1
        when cast(l.amount as integer) < 150000 then 2
        when cast(l.amount as integer) < 300000 then 3
        else 4
    end as BandKey,
    case when p.first_penalty < cast(l.date as integer) then 1 else 0 end as SignalKey,
    l.status as StatusKey,
    cast(l.amount as integer) as Principal
from loans l
left join penalties p on p.account_id = cast(l.account_id as integer)
order by LoanKey
