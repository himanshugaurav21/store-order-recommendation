"""Dashboard / analytics routes — role-aware (warehouse-backed).

store_manager  → an action queue (what needs review now, where to focus).
planner        → diagnostics across stores (override behavior, confidence, drivers).
"""

from fastapi import APIRouter, Query
from server import warehouse

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(role: str = Query("store_manager"), store_id: str | None = None):
    if role == "planner":
        return {
            "role": "planner",
            "summary": warehouse.get_planner_summary(),
            "override_by_department": warehouse.get_override_rate_by_department(),
            "top_override_stores": warehouse.get_top_override_stores(limit=10),
        }
    # default: store manager
    return {
        "role": "store_manager",
        "summary": warehouse.get_manager_summary(store_id),
        "pending_by_department": warehouse.get_manager_pending_by_department(store_id),
        "attention": warehouse.get_manager_attention(store_id, limit=8),
    }


@router.get("/override-by-department")
def override_by_department():
    return warehouse.get_override_rate_by_department()


@router.get("/top-override-stores")
def top_override_stores(department: str | None = None, limit: int = 10):
    return warehouse.get_top_override_stores(department, limit)
