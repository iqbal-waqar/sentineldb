"""Build a fresh ERP database from db/*.sql (used by the tests and the diagnosis script).

Needs a superuser connection (ADMIN_DATABASE_URL), like the Postgres container's
init step. Never point this at a database you care about: it drops and recreates.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .config import ROOT

DB_DIR = ROOT / "db"
DEFAULT_ADMIN_URL = "postgresql://postgres:postgres@localhost:55433/postgres"


def admin_url() -> str:
    return os.environ.get("ADMIN_DATABASE_URL", DEFAULT_ADMIN_URL)


def url_for(base_url: str, dbname: str, user: str | None = None, password: str | None = None) -> str:
    params = conninfo_to_dict(base_url)
    params["dbname"] = dbname
    if user:
        params["user"] = user
    if password is not None:
        params["password"] = password
    return make_conninfo(**params)


def role_password(env: str, default: str) -> str:
    """Logins are shared by every database on the server, so tests must use the real passwords."""
    return os.environ.get(env) or default


def build_database(dbname: str, base_url: str | None = None, *, ai_password: str | None = None,
                   app_password: str | None = None, template: str | None = None) -> dict[str, str]:
    """(Re)create dbname and return connection URLs for each role."""
    base = base_url or admin_url()
    ai_password = ai_password or role_password("AI_READER_PASSWORD", "ai_reader_change_me")
    app_password = app_password or role_password("SENTINEL_APP_PASSWORD", "sentinel_app_change_me")
    erp_password = role_password("ERP_APP_PASSWORD", "erp_app")
    with psycopg.connect(url_for(base, "postgres"), autocommit=True) as c:
        c.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(dbname)))
        if template:
            c.execute(sql.SQL("create database {} template {}").format(sql.Identifier(dbname),
                                                                      sql.Identifier(template)))
    if not template:
        with psycopg.connect(url_for(base, "postgres"), autocommit=True) as c:
            c.execute(sql.SQL("create database {}").format(sql.Identifier(dbname)))
        with psycopg.connect(url_for(base, dbname), autocommit=True) as c:
            for path in sorted(Path(DB_DIR).glob("*.sql")):
                c.execute(path.read_text())
    with psycopg.connect(url_for(base, dbname), autocommit=True) as c:
        c.execute(sql.SQL("alter role ai_reader password {}").format(sql.Literal(ai_password)))
        c.execute(sql.SQL("alter role sentinel_app password {}").format(sql.Literal(app_password)))
        c.execute(sql.SQL("alter role erp_app password {}").format(sql.Literal(erp_password)))
    return {
        "admin": url_for(base, dbname),
        "ai": url_for(base, dbname, "ai_reader", ai_password),
        "app": url_for(base, dbname, "sentinel_app", app_password),
        "legacy": url_for(base, dbname, "erp_app", erp_password),
    }


def drop_database(dbname: str, base_url: str | None = None) -> None:
    with psycopg.connect(url_for(base_url or admin_url(), "postgres"), autocommit=True) as c:
        c.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(dbname)))


def counts(admin_db_url: str) -> dict[str, float]:
    with psycopg.connect(admin_db_url) as c:
        customers, orders = c.execute(
            "select (select count(*) from customers), (select count(*) from orders)").fetchone()
        october = c.execute("select coalesce(round(sum(line_total_gbp), 2), 0) from v_sales "
                            "where order_date >= '2026-10-01' and order_date < '2026-11-01'").fetchone()[0]
    return {"customers": customers, "orders": orders, "october_revenue_gbp": float(october)}
