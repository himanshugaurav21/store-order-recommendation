"""Recommendation + reasoning agent route."""

from fastapi import APIRouter, HTTPException
from server import agent

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/analyze/{rec_id}")
def analyze(rec_id: str):
    result = agent.analyze(rec_id)
    if result.get("error"):
        raise HTTPException(404, result["error"])
    return result
