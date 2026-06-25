"""SQL Warehouse query layer (analytics + explainability) with 30s TTL cache.

Hot operational state (approval status, overrides, comments, queues) lives in
Lakebase; the warehouse is used for analytics aggregates and the explainability
feature breakdown that backs the Canvas page.
"""

from typing import Any
from cachetools import TTLCache
from databricks.sdk.service.sql import StatementState

from server.config import get_workspace_client, get_warehouse_id, get_catalog

_cache: TTLCache = TTLCache(maxsize=256, ttl=30)
_CATALOG: str | None = None


def _cat() -> str:
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = get_catalog()
    return _CATALOG


def _esc(value: str) -> str:
    return value.replace("'", "''")


def execute_query(sql: str) -> list[dict[str, Any]]:
    if sql in _cache:
        return _cache[sql]
    w = get_workspace_client()
    resp = w.statement_execution.execute_statement(
        warehouse_id=get_warehouse_id(), statement=sql, wait_timeout="30s")
    if resp.status and resp.status.state == StatementState.FAILED:
        msg = resp.status.error.message if resp.status.error else "Unknown"
        raise RuntimeError(f"SQL failed: {msg}")
    if not resp.result or not resp.manifest:
        _cache[sql] = []
        return []
    cols = [c.name for c in resp.manifest.schema.columns]
    rows = [dict(zip(cols, row)) for row in (resp.result.data_array or [])]
    _cache[sql] = rows
    return rows


def clear_cache() -> None:
    _cache.clear()


# ── Dashboard / analytics ─────────────────────────────────────────────

def get_planner_summary() -> dict[str, Any]:
    """Diagnostics across stores — the Planning & Enablement lens."""
    cat = _cat()
    rows = execute_query(f"""
        SELECT
            COUNT(*) AS total_recommendations,
            SUM(CASE WHEN was_overridden THEN 1 ELSE 0 END) AS override_count,
            ROUND(100.0 * SUM(CASE WHEN was_overridden THEN 1 ELSE 0 END) / COUNT(*), 1) AS override_rate_pct,
            ROUND(AVG(confidence_score), 3) AS avg_confidence,
            SUM(CASE WHEN approved_despite_low_confidence THEN 1 ELSE 0 END) AS low_conf_approvals,
            ROUND(AVG(stockout_risk_score), 3) AS avg_stockout_risk,
            ROUND(AVG(forecast_variance), 3) AS avg_forecast_variance
        FROM {cat}.gold.gold_recommendation_metrics
    """)
    return rows[0] if rows else {}


# Backwards-compatible alias.
def get_dashboard_summary(role: str | None = None) -> dict[str, Any]:
    return get_planner_summary()


def get_manager_summary(store_id: str | None = None) -> dict[str, Any]:
    """Action queue for a store manager — what needs my attention right now."""
    cat = _cat()
    scope = f"WHERE store_id = '{_esc(store_id)}'" if store_id else ""
    rows = execute_query(f"""
        SELECT
            SUM(CASE WHEN approval_status = 'pending' THEN 1 ELSE 0 END) AS pending_review,
            SUM(CASE WHEN approval_status = 'approved' THEN 1 ELSE 0 END) AS approved,
            SUM(CASE WHEN override_qty IS NOT NULL THEN 1 ELSE 0 END) AS overridden,
            SUM(CASE WHEN approval_status = 'pending' AND confidence_tier = 'LOW' THEN 1 ELSE 0 END) AS low_conf_pending,
            SUM(CASE WHEN approval_status = 'pending' AND stockout_risk_score >= 0.6 THEN 1 ELSE 0 END) AS high_stockout_pending
        FROM {cat}.serving.active_recommendations
        {scope}
    """)
    return rows[0] if rows else {}


def get_manager_pending_by_department(store_id: str | None = None) -> list[dict[str, Any]]:
    cat = _cat()
    scope = f"AND store_id = '{_esc(store_id)}'" if store_id else ""
    return execute_query(f"""
        SELECT department,
               COUNT(*) AS pending_count,
               ROUND(AVG(confidence_score), 3) AS avg_confidence
        FROM {cat}.serving.active_recommendations
        WHERE approval_status = 'pending' {scope}
        GROUP BY department
        ORDER BY pending_count DESC
    """)


def get_manager_attention(store_id: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    """Lowest-confidence / highest-risk pending items to review first."""
    cat = _cat()
    scope = f"AND store_id = '{_esc(store_id)}'" if store_id else ""
    return execute_query(f"""
        SELECT rec_id, store_name, sku_name, department, recommended_qty,
               confidence_score, confidence_tier, stockout_risk_score
        FROM {cat}.serving.active_recommendations
        WHERE approval_status = 'pending' {scope}
        ORDER BY stockout_risk_score DESC, confidence_score ASC
        LIMIT {int(limit)}
    """)


def get_override_rate_by_department() -> list[dict[str, Any]]:
    cat = _cat()
    return execute_query(f"""
        SELECT department,
               SUM(total_recommendations) AS total_recommendations,
               SUM(override_count) AS override_count,
               ROUND(100.0 * SUM(override_count) / SUM(total_recommendations), 1) AS override_rate_pct,
               ROUND(AVG(avg_confidence), 3) AS avg_confidence
        FROM {cat}.gold.gold_store_category_summary
        GROUP BY department
        ORDER BY override_rate_pct DESC
    """)


def get_top_override_stores(department: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    cat = _cat()
    where = f"WHERE department = '{_esc(department)}'" if department else ""
    return execute_query(f"""
        SELECT store_id, store_name, region, department, total_recommendations,
               override_count, override_rate_pct, avg_confidence, avg_adjustment_delta
        FROM {cat}.gold.gold_store_category_summary
        {where}
        ORDER BY override_rate_pct DESC
        LIMIT {limit}
    """)


# ── Explainability (Canvas) ───────────────────────────────────────────

def get_recommendation_explain(rec_id: str) -> dict[str, Any] | None:
    cat = _cat()
    rows = execute_query(f"""
        SELECT * FROM {cat}.serving.recommendation_explain
        WHERE rec_id = '{_esc(rec_id)}'
    """)
    if not rows:
        return None
    detail = rows[0]
    metrics = execute_query(f"""
        SELECT was_overridden, override_qty, manager_adjustment_delta, override_direction,
               override_reason_code, approval_status, approval_latency_hours,
               approved_despite_low_confidence
        FROM {cat}.gold.gold_recommendation_metrics
        WHERE rec_id = '{_esc(rec_id)}'
    """)
    if metrics:
        detail["override_context"] = metrics[0]
    return detail
