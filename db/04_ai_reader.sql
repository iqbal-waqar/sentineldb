-- SentinelDB, layer 4: the least-privilege role the AI assistant connects as.
--
-- A new Postgres role can do nothing until it is granted something. We grant
-- exactly three things: connect to this database, look up names in the public
-- schema, and SELECT from the three approved views. A view runs with its
-- owner's (erp_app's) permissions, so ai_reader can read a view without being
-- able to read the tables underneath it.
reset role;

do $$ begin
    if not exists (select from pg_roles where rolname = 'ai_reader') then
        -- The password is set separately (db/06_passwords.sh or the test setup).
        create role ai_reader login noinherit;
    end if;
end $$;

-- Start from nothing: PUBLIC (every role) loses its default rights on this
-- database and on the public schema. erp_app keeps what the application needs.
do $$ begin
    execute format('revoke all on database %I from public', current_database());
    execute format('grant connect on database %I to erp_app, ai_reader', current_database());
end $$;

revoke all on schema public from public;
grant usage, create on schema public to erp_app;

-- What the assistant may do. Nothing else.
grant usage on schema public to ai_reader;
revoke all on all tables in schema public from ai_reader;
grant select on v_sales, v_customers, v_products to ai_reader;

-- Tables erp_app creates in future are not readable by ai_reader either.
alter default privileges for role erp_app in schema public revoke all on tables from public;
