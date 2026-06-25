#!/usr/bin/env python3
"""
Phase 7: Certified Genie Space for store order analytics.

Run:
  source config.env
  python3 scripts/07_setup_genie.py
"""

import json
import os
import subprocess
import urllib.request
import urllib.error

CATALOG = os.environ.get("SOR_CATALOG", "store_order_rec")
PROFILE = os.environ.get("DATABRICKS_PROFILE", "DEFAULT")
WAREHOUSE_ID = os.environ.get("DATABRICKS_WAREHOUSE_ID", "")

print("=== Phase 7: Genie Space Setup ===")
print(f"  Catalog: {CATALOG}")

token = subprocess.check_output(
    ["databricks", "auth", "token", "--profile", PROFILE], text=True).strip()
token = json.loads(token)["access_token"] if token.startswith("{") else token

host_info = json.loads(subprocess.check_output(
    ["databricks", "auth", "describe", "--profile", PROFILE, "-o", "json"], text=True))
host = host_info.get("host", "").rstrip("/")


def api_call(method, path, data=None):
    url = f"{host}{path}"
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"  API Error {e.code}: {e.read().decode()[:300]}")
        return {}


tables = [
    f"{CATALOG}.gold.gold_recommendation_metrics",
    f"{CATALOG}.gold.gold_store_category_summary",
    f"{CATALOG}.gold.gold_recommendation_features",
]

# Certified shared business definitions for the planning & enablement team.
instructions = [
    "override_rate = percentage of recommendations that were overridden. In gold_store_category_summary use override_rate_pct; otherwise COUNT(was_overridden = true) / COUNT(*).",
    "approval_latency = hours between the recommendation date and the override/approval action (approval_latency_hours in gold_recommendation_metrics).",
    "recommendation_confidence = confidence_score (0-1). LOW < 0.5, MEDIUM 0.5-0.75, HIGH >= 0.75 (confidence_tier).",
    "forecast_variance = (forecast_units - recent realized weekly demand) / recent demand. Positive means the forecast is higher than recent sales.",
    "stockout_risk = stockout_risk_score (0-1), driven by low days-of-supply, recent stockouts, and a rising velocity trend.",
    "manager_adjustment_delta = override_qty - recommended_qty (manager_adjustment_delta). Positive = ordered above system, negative = ordered below.",
    "approved_despite_low_confidence = TRUE when confidence_score < 0.5 and approval_status = 'approved'.",
    "Departments include Produce, Dairy, Beverage, Bakery, Snacks, Frozen, Deli. 'last 14 days' filters on rec_date.",
    "Pilot stores have pilot_flag = true. High-impact categories are Produce, Beverage, Dairy.",
]

curated_questions = [
    "Show me stores with the highest override rate on produce recommendations in the last 14 days.",
    "Which recommendations were approved despite low confidence scores?",
    "Where are store managers consistently increasing orders above the system recommendation for beverage categories?",
    "Show me stores where recommended dairy orders were reduced despite positive sell-through trends.",
    "Which stores are repeatedly overriding beverage recommendations on weekends?",
]

genie_payload = {
    "display_name": "Store Order Recommendation Analytics",
    "description": "Ask about override rates, approval latency, recommendation confidence, "
                   "forecast variance, stockout risk, and manager adjustment behavior.",
    "warehouse_id": WAREHOUSE_ID,
    "table_identifiers": tables,
    "text_instructions": instructions,
    "curated_questions": curated_questions,
}

result = api_call("POST", "/api/2.0/genie/spaces", genie_payload)
space_id = result.get("space_id", result.get("id", ""))
if space_id:
    print(f"  Genie Space created: {space_id}")
    print(f"  URL: {host}/genie/rooms/{space_id}")
else:
    print("  Could not create Genie Space automatically. Create it in the UI with:")
    print(f"    Tables: {', '.join(tables)}")

print("\n=== Phase 7 Complete ===")
