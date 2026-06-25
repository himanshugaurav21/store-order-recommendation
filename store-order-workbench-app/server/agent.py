"""Order Recommendation + Reasoning Agent (4 steps, MLflow-traced).

Pipeline:
  Step 1: Validate signal freshness/completeness
  Step 2: Signal extraction (forecast, velocity, inventory, promo/event, prior override)
  Step 3: Composite recommended quantity + confidence/risk
  Step 4: LLM synthesis of the "why", grounded in retrieved tribal knowledge
"""

import json
import os
import time

from server.config import refresh_databricks_token
from server.warehouse import get_recommendation_explain
from server.llm import chat_completion, get_last_llm_metrics
from server.vector_search import find_tribal_knowledge

try:
    import mlflow
    _mlflow_ok = True
except Exception:
    _mlflow_ok = False


def _safe_float(v, d=0.0):
    try:
        return float(v) if v is not None else d
    except (ValueError, TypeError):
        return d


def analyze(rec_id: str) -> dict:
    """Run the full recommendation reasoning pipeline for one recommendation."""
    refresh_databricks_token()
    t_start = time.time()
    perf = {}

    data = get_recommendation_explain(rec_id)
    if not data:
        return {"error": f"No recommendation found for {rec_id}"}

    drivers = {}
    try:
        drivers = json.loads(data.get("drivers_json") or "{}")
    except Exception:
        drivers = {}

    # ── Step 1: Validate ──
    t0 = time.time()
    validation = _step1_validate(data, drivers)
    perf["step1_ms"] = int((time.time() - t0) * 1000)

    # ── Step 2: Signal extraction ──
    t0 = time.time()
    signals = _step2_signals(data, drivers)
    perf["step2_ms"] = int((time.time() - t0) * 1000)

    # ── Step 3: Composite recommendation ──
    t0 = time.time()
    rec = _step3_recommend(data, signals)
    perf["step3_ms"] = int((time.time() - t0) * 1000)

    # ── Tribal knowledge retrieval (non-fatal) ──
    t0 = time.time()
    try:
        q = f"{data.get('department','')} {data.get('category','')} {data.get('store_name','')} ordering"
        knowledge = find_tribal_knowledge(q, num_results=4)
    except Exception:
        knowledge = []
    perf["vs_ms"] = int((time.time() - t0) * 1000)

    # ── Step 4: LLM synthesis ──
    t0 = time.time()
    llm = _step4_llm(data, signals, rec, knowledge, validation)
    perf["step4_ms"] = int((time.time() - t0) * 1000)
    perf["total_ms"] = int((time.time() - t_start) * 1000)

    result = {
        "rec_id": rec_id,
        "store_id": data.get("store_id"),
        "sku_id": data.get("sku_id"),
        "validation": validation,
        "signals": signals,
        "recommendation": rec,
        "tribal_knowledge": knowledge,
        "llm_analysis": llm,
        "performance": perf,
    }
    _trace(rec_id, result)
    return result


def _step1_validate(data: dict, drivers: dict) -> dict:
    issues = []
    if data.get("forecast_units") is None:
        issues.append("Missing forecast")
    if data.get("on_hand_units") is None:
        issues.append("Missing on-hand inventory")
    if not drivers:
        issues.append("Driver breakdown unavailable")
    return {"valid": len(issues) == 0, "issues": issues}


def _step2_signals(data: dict, drivers: dict) -> dict:
    return {
        "forecast_units": _safe_float(data.get("forecast_units")),
        "on_hand_units": _safe_float(data.get("on_hand_units")),
        "days_of_supply": _safe_float(data.get("days_of_supply")),
        "avg_weekly_units_recent": _safe_float(data.get("avg_weekly_units_recent")),
        "recent_sell_through": _safe_float(data.get("recent_sell_through")),
        "velocity_trend": _safe_float(data.get("velocity_trend")),
        "promo_uplift_pct": _safe_float(drivers.get("promo_uplift_pct")),
        "event_uplift_pct": _safe_float(drivers.get("event_uplift_pct")),
        "base_daily_velocity": _safe_float(drivers.get("base_daily_velocity")),
        "stockout_events_60d": _safe_float(data.get("stockout_events_60d")),
        "stockout_risk_score": _safe_float(data.get("stockout_risk_score")),
        "forecast_variance": _safe_float(data.get("forecast_variance")),
        "current_recommended_qty": _safe_float(data.get("recommended_qty")),
        "system_confidence": _safe_float(data.get("confidence_score")),
    }


def _step3_recommend(data: dict, s: dict) -> dict:
    """Re-derive a recommended order qty from signals, rounded to case pack."""
    case_pack = max(1, int(_safe_float(data.get("case_pack"), 1)))
    lead_cover_days = 5.0
    base_need = s["base_daily_velocity"] * lead_cover_days
    uplift = 1.0 + s["promo_uplift_pct"] + s["event_uplift_pct"]
    raw_need = max(0.0, base_need * uplift - s["on_hand_units"])
    qty = int(round(raw_need / case_pack)) * case_pack

    # Confidence: penalize large uplift, recent stockouts, high forecast variance.
    conf = 0.9 - 0.25 * (s["promo_uplift_pct"] + s["event_uplift_pct"])
    if s["stockout_events_60d"] > 0:
        conf -= 0.1
    conf -= min(0.2, abs(s["forecast_variance"]) * 0.1)
    confidence = round(min(0.98, max(0.3, conf)), 3)
    risk = ("HIGH" if s["stockout_risk_score"] >= 0.6 else
            "MEDIUM" if s["stockout_risk_score"] >= 0.3 else "LOW")
    return {
        "recommended_qty": qty,
        "confidence": confidence,
        "stockout_risk": risk,
        "case_pack": case_pack,
        "delta_vs_system": qty - int(s["current_recommended_qty"]),
    }


def _step4_llm(data: dict, signals: dict, rec: dict, knowledge: list[dict], validation: dict) -> dict:
    model = os.environ.get("SERVING_ENDPOINT", "databricks-claude-sonnet-4-5")
    knowledge_text = "\n".join(
        f"  - [{k.get('source_type','note')}] {k.get('content','')}" for k in knowledge[:4]
    ) or "  No relevant peer notes found."

    prompt = f"""You are a retail store-ordering analyst. Explain the recommended order quantity for one SKU at one store, in plain language a store manager will trust.

SKU-STORE:
- SKU: {data.get('sku_id')} ({data.get('sku_name')})
- Store: {data.get('store_id')} ({data.get('store_name')})
- Department: {data.get('department')} / {data.get('category')}

SIGNALS:
- Base daily velocity: {signals['base_daily_velocity']}
- Recent avg weekly units: {signals['avg_weekly_units_recent']}, sell-through: {signals['recent_sell_through']}
- On hand: {signals['on_hand_units']} units, days of supply: {signals['days_of_supply']}
- Forecast over lead time: {signals['forecast_units']} units (variance vs recent: {signals['forecast_variance']})
- Promo uplift: {signals['promo_uplift_pct']}, local-event uplift: {signals['event_uplift_pct']}
- Stockout events (60d): {signals['stockout_events_60d']}, stockout risk: {signals['stockout_risk_score']}

RECOMMENDATION: {rec['recommended_qty']} units (case pack {rec['case_pack']}), confidence {rec['confidence']}, stockout risk {rec['stockout_risk']}.
Current system rec: {int(signals['current_recommended_qty'])} (delta {rec['delta_vs_system']}).
VALIDATION: valid={validation['valid']}, issues={validation['issues'] or 'None'}

RELEVANT PEER / TRIBAL KNOWLEDGE:
{knowledge_text}

Respond with EXACTLY this JSON:
{{"explanation": "3-5 sentence rationale for the recommended quantity", "key_drivers": [{{"driver": "name", "impact": "high|medium|low", "detail": "short"}}], "risk_flags": ["..."], "tribal_context_used": "how peer notes informed this (or 'none')", "suggested_action": "approve|adjust up|adjust down|review"}}"""

    try:
        t0 = time.time()
        raw = chat_completion([{"role": "user", "content": prompt}], max_tokens=800, temperature=0.2)
        latency = int((time.time() - t0) * 1000)
        out = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        out["llm_stats"] = {"model": model, "latency_ms": latency, "fallback": False,
                            **get_last_llm_metrics()}
        return out
    except Exception as e:
        return {
            "explanation": data.get("explanation_summary", "Recommendation derived from forecast and on-hand inventory."),
            "key_drivers": [{"driver": "forecast vs on-hand", "impact": "high", "detail": "lead-time coverage gap"}],
            "risk_flags": [rec["stockout_risk"] + " stockout risk"] if rec["stockout_risk"] != "LOW" else [],
            "tribal_context_used": "none (LLM unavailable)",
            "suggested_action": "review",
            "llm_stats": {"model": model, "fallback": True, "error": str(e)},
        }


def _trace(rec_id: str, result: dict) -> None:
    if not _mlflow_ok:
        return
    try:
        with mlflow.start_span(name="order_recommendation_agent") as span:
            span.set_inputs({"rec_id": rec_id})
            span.set_outputs({
                "recommended_qty": result["recommendation"]["recommended_qty"],
                "confidence": result["recommendation"]["confidence"],
                "total_ms": result["performance"]["total_ms"],
            })
    except Exception:
        pass
