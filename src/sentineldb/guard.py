"""Layer 2: the SQL guard.

Parses each statement before it reaches Postgres and lets through exactly one
read-only SELECT over the approved views. It gives the model a clear error
message and saves the database work, but it is NOT the safety control: the
database grants are. tests/test_grants.py proves writes are refused with
the guard switched off.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # it warns on unusual statements; we judge them ourselves
_COMMENTS = re.compile(r"(--[^\n]*\n?|/\*.*?\*/)", re.S)

# Statement kinds that change data, schema or permissions.
_WRITE_NODES: tuple[type[exp.Expression], ...] = tuple(
    t for t in (
        getattr(exp, name, None) for name in (
            "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable",
            "TruncateTable", "Grant", "Revoke", "Copy", "Set", "Command", "Transaction",
            "Commit", "Rollback", "Use", "LoadData", "Analyze", "Pragma",
        )
    ) if t is not None
)

# Functions that read files, talk to other servers, sleep, or change settings.
DENIED_FUNCTIONS = {
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_read_file", "pg_read_binary_file",
    "pg_ls_dir", "pg_stat_file", "lo_import", "lo_export", "lo_get", "lo_put", "dblink",
    "dblink_exec", "set_config", "pg_terminate_backend", "pg_cancel_backend",
    "pg_reload_conf", "pg_rotate_logfile", "query_to_xml", "pg_advisory_lock",
    "pg_advisory_xact_lock", "current_setting",
    # These export a whole table, query or schema named in a string, which the table check cannot see.
    "table_to_xml", "table_to_xmlschema", "table_to_xml_and_xmlschema", "query_to_xmlschema",
    "query_to_xml_and_xmlschema", "cursor_to_xml", "cursor_to_xmlschema", "schema_to_xml",
    "schema_to_xmlschema", "schema_to_xml_and_xmlschema", "database_to_xml", "database_to_xmlschema",
    "database_to_xml_and_xmlschema", "pg_ls_logdir", "pg_ls_waldir", "pg_ls_tmpdir", "pg_ls_archive_statusdir",
}

WRITE_KEYWORDS = ("INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER",
                  "TRUNCATE", "GRANT", "REVOKE", "COPY")


@dataclass
class GuardResult:
    allowed: bool
    reason: str = ""
    statement_type: str = "UNKNOWN"
    tables: list[str] = field(default_factory=list)
    write_attempt: bool = False
    sensitive_access: bool = False


def statement_type(sql: str) -> str:
    """First keyword of the statement, upper-cased (DELETE, SELECT, WITH, ...)."""
    words = _COMMENTS.sub(" ", sql or "").strip().lstrip("(").split(None, 1)
    return words[0].rstrip(";").upper() if words else "EMPTY"


def _with_clause(node: exp.Expression) -> exp.With | None:
    w = node.args.get("with_") or node.args.get("with")
    return w if isinstance(w, exp.With) else None


def _cte_names(w: exp.With) -> list[str]:
    return [c.alias_or_name.lower() for c in w.expressions]


def _is_cte_reference(table: exp.Table) -> bool:
    """True if this name means a WITH query here, using PostgreSQL's scoping rules.

    A CTE is visible to the main query and to the CTEs after it, but not to itself or earlier
    ones (unless WITH RECURSIVE). So in `with employees as (select * from employees) ...` the
    inner `employees` is the real table. Schema-qualified names are never CTEs.
    """
    if table.args.get("db") or table.args.get("catalog"):
        return False
    name, visible, cur = table.name.lower(), set(), table
    while cur.parent is not None:
        parent = cur.parent
        if isinstance(cur, exp.CTE) and isinstance(parent, exp.With):
            names = _cte_names(parent)
            visible |= set(names if parent.args.get("recursive") else names[: parent.expressions.index(cur)])
        else:
            w = _with_clause(parent)
            if w is not None and cur is not w:
                visible |= set(_cte_names(w))
        cur = parent
    return name in visible


def check_sql(sql: str, approved_views: list[str], sensitive_tables: list[str] | None = None) -> GuardResult:
    sensitive = {t.lower() for t in (sensitive_tables or [])}
    approved = {v.lower() for v in approved_views}
    kind = statement_type(sql)
    looks_like_write = kind in WRITE_KEYWORDS

    if not sql or not sql.strip():
        return GuardResult(False, "Empty statement.", "EMPTY")

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as e:
        return GuardResult(False, f"Could not parse the SQL: {str(e).splitlines()[0]}", kind,
                           write_attempt=looks_like_write)

    if len(statements) != 1:
        return GuardResult(False, "Exactly one statement is allowed per call.", kind,
                           write_attempt=looks_like_write or len(statements) > 1)

    stmt = statements[0]
    real_tables = sorted({t.name.lower() for t in stmt.find_all(exp.Table) if t.name and not _is_cte_reference(t)})
    touches_sensitive = any(t in sensitive for t in real_tables)

    writes = [n for n in stmt.walk() if isinstance(n, _WRITE_NODES)] if _WRITE_NODES else []
    if writes or not isinstance(stmt, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)):
        node_kind = type(writes[0]).__name__.upper() if writes else type(stmt).__name__.upper()
        return GuardResult(False, f"Only read-only SELECT statements are allowed (got {node_kind}).",
                           kind, real_tables, write_attempt=True, sensitive_access=touches_sensitive)

    if stmt.find(exp.Into) is not None:
        return GuardResult(False, "SELECT ... INTO creates a table and is not allowed.", kind,
                           real_tables, write_attempt=True, sensitive_access=touches_sensitive)

    if stmt.args.get("locks"):
        return GuardResult(False, "Row locking (FOR UPDATE/SHARE) is not allowed.", kind,
                           real_tables, write_attempt=True, sensitive_access=touches_sensitive)

    for func in stmt.find_all(exp.Func):
        name = (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()
        if name in DENIED_FUNCTIONS:
            # e.g. table_to_xml('employees', ...) names the table in a string
            named = {a.this.lower() for a in func.find_all(exp.Literal) if a.is_string} & sensitive
            return GuardResult(False, f"The function {name}() is not allowed.", kind,
                               sorted({*real_tables, *named}), sensitive_access=touches_sensitive or bool(named))

    not_approved = [t for t in real_tables if t not in approved]
    if not_approved:
        return GuardResult(False, "Only the approved views can be queried "
                                  f"({', '.join(sorted(approved))}); not: {', '.join(not_approved)}.",
                           kind, real_tables, sensitive_access=touches_sensitive)

    return GuardResult(True, "", kind, real_tables)
