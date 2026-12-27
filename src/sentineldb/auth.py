"""Users of the web interface: password hashing, the users table and session tokens.

Users live in app.users, reached through the sentinel_app role. The assistant's
role (ai_reader) cannot see this schema.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import psycopg

ITERATIONS = 240_000
ROLES = ("admin", "analyst")
TOKEN_HOURS = 8


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)


def secret_key() -> str:
    key = os.environ.get("SECRET_KEY")
    if not key:
        # A random key per process: sessions end on restart. Set SECRET_KEY in production.
        key = os.environ.setdefault("SECRET_KEY", secrets.token_hex(32))
    return key


def issue_token(username: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": username, "role": role, "iat": now, "exp": now + timedelta(hours=TOKEN_HOURS)},
                      secret_key(), algorithm="HS256")


def read_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, secret_key(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


class UserStore:
    def __init__(self, url: str):
        self.url = url

    def _conn(self) -> psycopg.Connection:
        return psycopg.connect(self.url, autocommit=True)

    def get(self, username: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("select username, password_hash, role from app.users where username = %s",
                            (username,)).fetchone()
        return None if row is None else {"username": row[0], "password_hash": row[1], "role": row[2]}

    def create(self, username: str, password: str, role: str = "analyst") -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if len(password) < 8:
            raise ValueError("password must be at least 8 characters")
        with self._conn() as c:
            c.execute("insert into app.users (username, password_hash, role) values (%s, %s, %s) "
                      "on conflict (username) do update set password_hash = excluded.password_hash, "
                      "role = excluded.role", (username, hash_password(password), role))

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        user = self.get(username)
        if user and verify_password(password, user["password_hash"]):
            return {"username": user["username"], "role": user["role"]}
        return None

    def list(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("select username, role, created_at from app.users order by username").fetchall()
        return [{"username": u, "role": r, "created_at": t.isoformat()} for u, r, t in rows]

    def integrity(self) -> dict[str, int]:
        """Row counts of the tables the Monday incident damaged (via erp_row_counts())."""
        with self._conn() as c:
            customers, orders, lines = c.execute("select * from public.erp_row_counts()").fetchone()
        return {"customers": customers, "orders": orders, "order_lines": lines}

    def ensure_admin(self) -> None:
        """Create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD if it does not exist."""
        name, pw = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
        if name and pw and self.get(name) is None:
            self.create(name, pw, "admin")
