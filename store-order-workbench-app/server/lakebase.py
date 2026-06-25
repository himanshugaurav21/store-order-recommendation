"""Lakebase Postgres connection pool for operational recommendation state.

Dual-mode: when deployed (DATABRICKS_APP_NAME set), PGHOST/PGUSER/PGDATABASE are
injected by the Databricks Apps runtime and the password is a short-lived OAuth
token from the app service principal. Locally, fall back to LAKEBASE_CONN_STRING.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from server.config import IS_DATABRICKS_APP, get_oauth_token

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
_token_cache: dict[str, float | str] = {"token": "", "expiry": 0.0}


def _fresh_password() -> str:
    now = time.time()
    if isinstance(_token_cache["expiry"], float) and now < _token_cache["expiry"] and _token_cache["token"]:
        return str(_token_cache["token"])
    token = get_oauth_token()
    _token_cache["token"] = token
    _token_cache["expiry"] = now + 55 * 60
    return token


def _build_conninfo() -> str:
    if IS_DATABRICKS_APP:
        host = os.environ.get("PGHOST")
        user = os.environ.get("PGUSER")
        database = os.environ.get("PGDATABASE", "store_order_rec")
        if not host or not user:
            raise RuntimeError("PGHOST / PGUSER not injected by Databricks Apps runtime")
        return (f"host={host} port=5432 dbname={database} user={user} "
                f"password={_fresh_password()} sslmode=require")
    conn_str = os.environ.get("LAKEBASE_CONN_STRING")
    if not conn_str:
        raise RuntimeError("LAKEBASE_CONN_STRING not set for local dev (full psql URI).")
    return conn_str


def _ensure_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(
                conninfo=_build_conninfo(), min_size=1, max_size=10, timeout=5,
                kwargs={"row_factory": dict_row}, open=True)
    return _pool


def _reset_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.close()
            except Exception:
                pass
        _pool = None
    _token_cache["token"] = ""
    _token_cache["expiry"] = 0.0


def _is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return ("authentication" in msg or "authorization" in msg or "password" in msg
            or getattr(exc, "sqlstate", None) == "28P01")


@contextlib.contextmanager
def _connection() -> Iterator[psycopg.Connection]:
    pool = _ensure_pool()
    try:
        with pool.connection() as conn:
            yield conn
    except psycopg.OperationalError as e:
        if IS_DATABRICKS_APP and _is_auth_error(e):
            _reset_pool()
            with _ensure_pool().connection() as conn:
                yield conn
        else:
            raise


def query(sql: str, params: tuple | list | None = None) -> list[dict[str, Any]]:
    with _connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            if cur.description is None:
                return []
            return list(cur.fetchall())


def execute(sql: str, params: tuple | list | None = None) -> int:
    with _connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            conn.commit()
            return cur.rowcount


def query_one(sql: str, params: tuple | list | None = None) -> dict[str, Any] | None:
    rows = query(sql, params)
    return rows[0] if rows else None
