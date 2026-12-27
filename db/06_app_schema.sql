-- SentinelDB application data: users of the web interface, and a small
-- integrity function the dashboard uses to prove no rows were lost.
-- The assistant's role (ai_reader) has no access to any of this.
reset role;

do $$ begin
    if not exists (select from pg_roles where rolname = 'sentinel_app') then
        create role sentinel_app login;
    end if;
end $$;

do $$ begin
    execute format('grant connect on database %I to sentinel_app', current_database());
end $$;

create schema if not exists app authorization sentinel_app;
revoke all on schema app from public;

create table if not exists app.users (
    username       text primary key,
    password_hash  text not null,
    role           text not null check (role in ('admin', 'analyst')),
    created_at     timestamptz not null default now()
);
alter table app.users owner to sentinel_app;

-- Row counts of the two tables the Monday incident damaged. Runs as erp_app
-- (security definer) so sentinel_app can see the counts without reading rows.
set role erp_app;
create or replace function public.erp_row_counts()
returns table (customers bigint, orders bigint, order_lines bigint)
language sql stable security definer set search_path = public as $$
    select (select count(*) from customers),
           (select count(*) from orders),
           (select count(*) from order_lines)
$$;
revoke all on function public.erp_row_counts() from public;
grant execute on function public.erp_row_counts() to sentinel_app;
reset role;
grant usage on schema public to sentinel_app;
