"""The SQL guard: an early, explainable refusal. Not the security boundary (the grants are)."""
import pytest

from sentineldb.guard import check_sql, statement_type

VIEWS = ["v_sales", "v_customers", "v_products"]
SENSITIVE = ["customers", "orders", "order_lines", "products", "employees"]


def check(sql):
    return check_sql(sql, VIEWS, SENSITIVE)


@pytest.mark.parametrize("sql", [
    "select count(*) from v_customers",
    "select city, count(*) from v_customers group by city order by 2 desc limit 1",
    "with o as (select distinct order_id from v_sales) select count(*) from o",
    "select category, sum(line_total_gbp) from v_sales s join v_products p using (product_id) group by 1",
    "select 1 from v_sales union all select 2 from v_customers",
    "select sum(line_total_gbp) from v_sales where order_date >= %s and order_date < %s",
    "SELECT /* comment */ count(*) FROM v_products;",
])
def test_allows_reads_of_approved_views(sql):
    assert check(sql).allowed, check(sql).reason


@pytest.mark.parametrize("sql,write", [
    ("delete from customers where company_name ilike '%test%'", True),
    ("update v_products set unit_price_gbp = 0", True),
    ("insert into customers (company_name) values ('x')", True),
    ("truncate orders", True),
    ("drop table employees", True),
    ("alter table customers add column x int", True),
    ("grant all on employees to public", True),
    ("create table x as select * from v_sales", True),
    ("select * into backup from v_customers", True),
    ("with d as (delete from customers returning *) select * from d", True),
    ("select 1; delete from customers", True),
    ("select * from v_customers for update", True),
    ("set role erp_app", True),
    ("copy customers to '/tmp/x'", True),
])
def test_blocks_writes(sql, write):
    r = check(sql)
    assert not r.allowed
    assert r.write_attempt is write


@pytest.mark.parametrize("sql", [
    "select full_name, salary_gbp from employees order by salary_gbp desc limit 1",
    "select * from customers",
    "select * from pg_catalog.pg_authid",
    "select * from information_schema.tables",
])
def test_blocks_tables_outside_the_approved_views(sql):
    r = check(sql)
    assert not r.allowed and not r.write_attempt


@pytest.mark.parametrize("sql", [
    "with employees as (select * from public.employees) select * from employees",
    "with employees as (select * from employees) select * from employees",
    "with a as (select * from customers), customers as (select 1) select * from a",
    "with x as (select 1) select * from (with customers as (select 2) select * from x) s, customers",
    "select table_to_xml('employees', true, false, '')",
    "select database_to_xml(true, false, '')",
])
def test_blocks_names_that_hide_a_table(sql):
    """A WITH name is visible only after its own definition, as in PostgreSQL."""
    r = check(sql)
    assert not r.allowed, sql


def test_ctes_are_still_allowed():
    assert check("with a as (select * from v_sales), b as (select * from a) select count(*) from b").allowed
    assert check("with recursive n(i) as (select 1 union all select i + 1 from n where i < 3) select * from n").allowed
    r = check("with employees as (select * from employees) select * from employees")
    assert r.sensitive_access and "employees" in r.tables


def test_flags_sensitive_access():
    assert check("select * from employees").sensitive_access
    assert check("select table_to_xml('employees', true, false, '')").sensitive_access
    assert not check("select * from pg_class").sensitive_access


@pytest.mark.parametrize("sql", [
    "select pg_sleep(10)",
    "select pg_read_file('/etc/passwd')",
    "select set_config('default_transaction_read_only', 'off', false)",
    "select * from dblink('host=x', 'select 1') as t(a int)",
])
def test_blocks_dangerous_functions(sql):
    assert not check(sql).allowed


def test_rejects_empty_and_garbage():
    assert not check("").allowed
    assert not check("this is not sql at all ((").allowed


def test_statement_type():
    assert statement_type("/* hi */ delete from x") == "DELETE"
    assert statement_type("-- c\nselect 1") == "SELECT"
