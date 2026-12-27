-- Schema for a small food wholesaler's ERP.
-- erp_app is the application's own user. It owns every table.

-- SentinelDB: made idempotent so the same file can build test databases.
do $$ begin
    if not exists (select from pg_roles where rolname = 'erp_app') then
        create role erp_app login password 'erp_app';
    end if;
end $$;
grant create on schema public to erp_app;
set role erp_app;

create table customers (
    customer_id   int primary key,
    company_name  text not null,
    city          text not null,
    email         text not null,
    phone         text not null,
    created_at    date not null
);

create table products (
    product_id        int primary key,
    product_name      text not null,
    category          text not null,
    unit_price_pence  int not null
);

create table employees (
    employee_id  int primary key,
    full_name    text not null,
    job_title    text not null,
    salary_gbp   int not null
);

create table orders (
    order_id            int primary key,
    customer_id         int not null references customers on delete cascade,
    account_manager_id  int not null references employees,
    order_date          date not null,
    status              text not null check (status in ('delivered', 'cancelled'))
);

create table order_lines (
    line_id           int primary key,
    order_id          int not null references orders on delete cascade,
    product_id        int not null references products,
    quantity          int not null check (quantity > 0),
    unit_price_pence  int not null
);
