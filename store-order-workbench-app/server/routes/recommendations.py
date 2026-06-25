"""Recommendation workbench routes.

Operational state is served from Unity Catalog `serving.*` Delta tables via the
warehouse (server/store.py). The Canvas explainability payload comes from the
warehouse feature tables (server/warehouse.py). Swappable to Lakebase later.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import store, warehouse

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


@router.get("")
def list_recommendations(store_id: str | None = None, department: str | None = None,
                         status: str | None = None, pilot_only: bool = False, limit: int = 100):
    return store.list_recommendations(store_id, department, status, pilot_only, limit)


@router.get("/queues/summary")
def queue_summary():
    return store.queue_summary()


@router.get("/{rec_id}")
def get_recommendation(rec_id: str):
    rec = store.get_recommendation(rec_id)
    if not rec:
        raise HTTPException(404, f"Recommendation {rec_id} not found")
    return rec


@router.get("/{rec_id}/explain")
def explain(rec_id: str):
    detail = warehouse.get_recommendation_explain(rec_id)
    if not detail:
        raise HTTPException(404, f"No explainability data for {rec_id}")
    return detail


class ActionBody(BaseModel):
    final_qty: int | None = None
    reason_code: str | None = None
    comment: str | None = None
    actor: str = "store.manager@albertsons.com"
    actor_role: str = "store_manager"


@router.post("/{rec_id}/approve")
def approve(rec_id: str, body: ActionBody):
    rec = store.get_recommendation(rec_id)
    if not rec:
        raise HTTPException(404, f"Recommendation {rec_id} not found")
    final = body.final_qty if body.final_qty is not None else rec.get("recommended_qty")
    return store.approve(rec_id, final, body.reason_code, body.comment, body.actor, body.actor_role)


@router.post("/{rec_id}/override")
def override(rec_id: str, body: ActionBody):
    if body.final_qty is None:
        raise HTTPException(400, "final_qty is required for an override")
    if not store.get_recommendation(rec_id):
        raise HTTPException(404, f"Recommendation {rec_id} not found")
    return store.override(rec_id, body.final_qty, body.reason_code, body.comment,
                          body.actor, body.actor_role)
