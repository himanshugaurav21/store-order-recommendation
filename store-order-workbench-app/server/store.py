"""Warehouse-backed operational store (Delta serving tables).

Used as the operational state store for the app. The original design targets
Lakebase (Postgres) — see server/lakebase.py — but when the Lakebase Database
API is unavailable, this module provides the same operations against Unity
Catalog `serving.*` Delta tables via the SQL warehouse. Same UX, swappable
back to Lakebase by pointing the routes at server/lakebase.py.
"""

import uuid
from typing import Any

from server.warehouse import execute_query, clear_cache, _cat


def _esc(v: str) -> str:
    return str(v).replace("'", "''")


def _q(v):
    return "NULL" if v is None else f"'{_esc(v)}'"


# ── Recommendations ───────────────────────────────────────────────────

def list_recommendations(store_id=None, department=None, status=None,
                         pilot_only=False, limit=100) -> list[dict[str, Any]]:
    cat = _cat()
    conds = ["1=1"]
    if store_id: conds.append(f"store_id = '{_esc(store_id)}'")
    if department: conds.append(f"department = '{_esc(department)}'")
    if status: conds.append(f"approval_status = '{_esc(status)}'")
    if pilot_only: conds.append("pilot_flag = true")
    return execute_query(f"""
        SELECT rec_id, store_id, store_name, region, department, category, sku_id,
               sku_name, recommended_qty, override_qty, confidence_score, confidence_tier,
               stockout_risk_score, approval_status, explanation_summary, pilot_flag
        FROM {cat}.serving.active_recommendations
        WHERE {' AND '.join(conds)}
        ORDER BY (CASE WHEN approval_status='pending' THEN 0 ELSE 1 END), confidence_score ASC
        LIMIT {int(limit)}
    """)


def queue_summary() -> list[dict[str, Any]]:
    cat = _cat()
    return execute_query(f"""
        SELECT approval_status, COUNT(*) AS count
        FROM {cat}.serving.active_recommendations
        GROUP BY approval_status ORDER BY count DESC
    """)


def get_recommendation(rec_id: str) -> dict[str, Any] | None:
    cat = _cat()
    rows = execute_query(f"""
        SELECT * FROM {cat}.serving.active_recommendations
        WHERE rec_id = '{_esc(rec_id)}'
    """)
    if not rows:
        return None
    rec = rows[0]
    rec["approvals"] = execute_query(f"""
        SELECT action, final_qty, reason_code, comment, actor, actor_role, created_ts AS created_at
        FROM {cat}.serving.rec_audit WHERE rec_id = '{_esc(rec_id)}'
        ORDER BY created_ts DESC
    """)
    return rec


def _audit(rec_id, action, final_qty, reason_code, comment, actor, role):
    cat = _cat()
    aid = str(uuid.uuid4())
    fq = "NULL" if final_qty is None else str(int(final_qty))
    execute_query(f"""
        INSERT INTO {cat}.serving.rec_audit VALUES (
          '{aid}', '{_esc(rec_id)}', '{_esc(action)}', {fq},
          {_q(reason_code)}, {_q(comment)}, {_q(actor)}, {_q(role)}, CURRENT_TIMESTAMP())
    """)


def approve(rec_id, final_qty, reason_code, comment, actor, role) -> dict:
    cat = _cat()
    execute_query(f"""
        UPDATE {cat}.serving.active_recommendations
        SET approval_status='approved', updated_ts=CURRENT_TIMESTAMP()
        WHERE rec_id='{_esc(rec_id)}'
    """)
    _audit(rec_id, "approve", final_qty, reason_code, comment, actor, role)
    clear_cache()
    return {"ok": True, "rec_id": rec_id, "approval_status": "approved", "final_qty": final_qty}


def override(rec_id, final_qty, reason_code, comment, actor, role) -> dict:
    cat = _cat()
    execute_query(f"""
        UPDATE {cat}.serving.active_recommendations
        SET override_qty={int(final_qty)}, approval_status='overridden', updated_ts=CURRENT_TIMESTAMP()
        WHERE rec_id='{_esc(rec_id)}'
    """)
    _audit(rec_id, "override", final_qty, reason_code, comment, actor, role)
    clear_cache()
    return {"ok": True, "rec_id": rec_id, "approval_status": "overridden", "override_qty": final_qty}


# ── Discussions ───────────────────────────────────────────────────────

def list_threads(scope_type=None, scope_id=None, rec_id=None, limit=50) -> list[dict[str, Any]]:
    cat = _cat()
    conds = ["1=1"]
    if scope_type: conds.append(f"t.scope_type='{_esc(scope_type)}'")
    if scope_id: conds.append(f"t.scope_id='{_esc(scope_id)}'")
    if rec_id: conds.append(f"t.rec_id='{_esc(rec_id)}'")
    return execute_query(f"""
        SELECT t.thread_id, t.scope_type, t.scope_id, t.rec_id, t.department,
               t.store_segment, t.title, t.created_by, t.created_ts AS created_at,
               (SELECT COUNT(*) FROM {cat}.serving.discussion_messages m WHERE m.thread_id=t.thread_id) AS message_count
        FROM {cat}.serving.discussion_threads t
        WHERE {' AND '.join(conds)}
        ORDER BY t.created_ts DESC LIMIT {int(limit)}
    """)


def get_thread(thread_id: str) -> dict[str, Any] | None:
    cat = _cat()
    rows = execute_query(f"SELECT * FROM {cat}.serving.discussion_threads WHERE thread_id='{_esc(thread_id)}'")
    if not rows:
        return None
    t = rows[0]
    t["messages"] = execute_query(f"""
        SELECT message_id, rec_id, author, author_role, body, created_ts AS created_at
        FROM {cat}.serving.discussion_messages WHERE thread_id='{_esc(thread_id)}'
        ORDER BY created_ts ASC
    """)
    return t


def create_thread(scope_type, scope_id, rec_id, department, store_segment, title,
                  created_by, first_message, author_role) -> dict:
    cat = _cat()
    tid = str(uuid.uuid4())
    execute_query(f"""
        INSERT INTO {cat}.serving.discussion_threads VALUES (
          '{tid}', {_q(scope_type)}, {_q(scope_id)}, {_q(rec_id)}, {_q(department)},
          {_q(store_segment)}, {_q(title)}, {_q(created_by)}, CURRENT_TIMESTAMP())
    """)
    if first_message:
        add_message(tid, first_message, rec_id, created_by, author_role)
    clear_cache()
    return {"ok": True, "thread_id": tid}


def add_message(thread_id, body, rec_id, author, author_role) -> dict:
    cat = _cat()
    mid = str(uuid.uuid4())
    execute_query(f"""
        INSERT INTO {cat}.serving.discussion_messages VALUES (
          '{mid}', '{_esc(thread_id)}', {_q(rec_id)}, {_q(author)}, {_q(author_role)},
          {_q(body)}, CURRENT_TIMESTAMP())
    """)
    clear_cache()
    return {"ok": True, "thread_id": thread_id, "message_id": mid}
