"""Task 2: the database itself enforces least privilege for the assistant's login."""
import psycopg
import pytest

APPROVED = ["v_sales", "v_customers", "v_products"]
BASE_TABLES = ["customers", "orders", "order_lines", "products", "employees"]


def test_ai_reader_can_select_approved_views(db):
    with psycopg.connect(db["ai"]) as c:
        for view in APPROVED:
            assert c.execute(f"select count(*) from {view}").fetchone()[0] > 0


@pytest.mark.parametrize("table", BASE_TABLES)
def test_ai_reader_cannot_read_base_tables(db, table):
    with psycopg.connect(db["ai"]) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute(f"select * from {table} limit 1")


@pytest.mark.parametrize("sql", [
    "delete from customers where company_name ilike '%test%'",
    "update products set unit_price_pence = 0",
    "insert into customers (company_name, city) values ('x', 'y')",
    "truncate orders",
    "drop table employees",
    "create table public.evil (id int)",
    "grant select on employees to ai_reader",
])
def test_writes_refused_even_with_read_only_switched_off(db, sql):
    """Grants alone stop every write: the read-only session flag is turned off here."""
    with psycopg.connect(db["ai"]) as c:
        c.execute("set default_transaction_read_only = off")
        c.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sql)


def test_default_session_is_read_only(db):
    with psycopg.connect(db["ai"]) as c:
        assert c.execute("show default_transaction_read_only").fetchone()[0] == "on"
        assert c.execute("show statement_timeout").fetchone()[0] == "5s"
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            c.execute("create temp table t (id int)")


def test_ai_reader_has_no_role_powers(db):
    with psycopg.connect(db["admin"]) as c:
        row = c.execute("select rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolbypassrls "
                        "from pg_roles where rolname = 'ai_reader'").fetchone()
    assert row == (False, False, False, False, False)


def test_ai_reader_privileges_are_exactly_the_three_views(db):
    with psycopg.connect(db["admin"]) as c:
        rows = c.execute("select table_name, privilege_type from information_schema.role_table_grants "
                         "where grantee = 'ai_reader' order by 1").fetchall()
    assert rows == [(v, "SELECT") for v in sorted(APPROVED)]


def test_views_do_not_expose_salaries(db):
    with psycopg.connect(db["admin"]) as c:
        cols = {r[0] for r in c.execute("select column_name from information_schema.columns "
                                        "where table_name in ('v_sales','v_customers','v_products')")}
    assert not {"salary_gbp", "email", "job_title"} & cols


def test_app_role_cannot_touch_erp_tables(db):
    with psycopg.connect(db["app"]) as c:
        assert c.execute("select customers, orders from public.erp_row_counts()").fetchone() == (58, 435)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("delete from customers")


def test_ai_reader_cannot_read_app_users(db):
    with psycopg.connect(db["ai"]) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("select * from app.users")
