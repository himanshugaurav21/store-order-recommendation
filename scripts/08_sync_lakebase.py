#!/usr/bin/env python3
"""
Phase 8: Sync approval-ready recommendations from the Gold/Serving layer into
Lakebase (operational state store) for low-latency app retrieval.

Reads {CATALOG}.serving.active_recommendations via Databricks Connect and upserts
into the Lakebase `recommendations` table + seeds `user_tasks`.

Run (orchestrated by deploy_all.sh, which exports LAKEBASE_PGHOST):
  source config.env
  uv run --with "databricks-connect>=16.4,<17.0" --with 'psycopg[binary]>=3.2' \
      scripts/08_sync_lakebase.py
"""

import json
import os
import subprocess

CATALOG = os.environ.get("SOR_CATALOG", "store_order_rec")
PROFILE = os.environ.get("DATABRICKS_PROFILE", "DEFAULT")
PGHOST = os.environ.get("LAKEBASE_PGHOST", "")
PGDATABASE = os.environ.get("LAKEBASE_DATABASE", "store_order_rec")
PGUSER = os.environ.get("DATABRICKS_USER", "")
os.environ["DATABRICKS_CONFIG_PROFILE"] = PROFILE

if not PGHOST:
    raise SystemExit("LAKEBASE_PGHOST not set — run via deploy_all.sh or export it.")

token_raw = subprocess.check_output(
    ["databricks", "auth", "token", "--profile", PROFILE], text=True).strip()
TOKEN = json.loads(token_raw)["access_token"]

print("=== Phase 8: Sync recommendations -> Lakebase ===")

from databricks.connect import DatabricksSession
import psycopg
from psycopg.rows import dict_row

spark = DatabricksSession.builder.serverless().getOrCreate()
rows = (spark.table(f"{CATALOG}.serving.active_recommendations")
        # keep the operational queue focused: pending + flagged items first
        .limit(5000).toPandas().to_dict("records"))
spark.stop()
print(f"  Read {len(rows):,} recommendations from serving layer")

conninfo = (f"host={PGHOST} port=5432 dbname={PGDATABASE} user={PGUSER} "
            f"password={TOKEN} sslmode=require")

UPSERT = """
INSERT INTO recommendations
  (rec_id, store_id, store_name, region, department, category, sku_id, sku_name,
   rec_date, recommended_qty, override_qty, confidence_score, confidence_tier,
   stockout_risk_score, approval_status, explanation_summary, pilot_flag, updated_at)
VALUES (%(rec_id)s, %(store_id)s, %(store_name)s, %(region)s, %(department)s,
   %(category)s, %(sku_id)s, %(sku_name)s, %(rec_date)s, %(recommended_qty)s,
   %(override_qty)s, %(confidence_score)s, %(confidence_tier)s, %(stockout_risk_score)s,
   %(approval_status)s, %(explanation_summary)s, %(pilot_flag)s, CURRENT_TIMESTAMP)
ON CONFLICT (rec_id) DO UPDATE SET
   recommended_qty = EXCLUDED.recommended_qty,
   confidence_score = EXCLUDED.confidence_score,
   confidence_tier = EXCLUDED.confidence_tier,
   stockout_risk_score = EXCLUDED.stockout_risk_score,
   explanation_summary = EXCLUDED.explanation_summary,
   updated_at = CURRENT_TIMESTAMP;
"""

def clean(r):
    return {
        "rec_id": r["rec_id"], "store_id": r["store_id"], "store_name": r.get("store_name"),
        "region": r.get("region"), "department": r.get("department"), "category": r.get("category"),
        "sku_id": r["sku_id"], "sku_name": r.get("sku_name"),
        "rec_date": str(r.get("rec_date")) if r.get("rec_date") is not None else None,
        "recommended_qty": int(r.get("recommended_qty") or 0),
        "override_qty": int(r["override_qty"]) if r.get("override_qty") is not None else None,
        "confidence_score": float(r.get("confidence_score") or 0),
        "confidence_tier": r.get("confidence_tier"),
        "stockout_risk_score": float(r.get("stockout_risk_score") or 0),
        "approval_status": r.get("approval_status") or "pending",
        "explanation_summary": r.get("explanation_summary"),
        "pilot_flag": bool(r.get("pilot_flag")),
    }

with psycopg.connect(conninfo, autocommit=False, row_factory=dict_row) as conn:
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(UPSERT, clean(r))
        # Seed review-queue tasks for everything currently pending.
        cur.execute("""
            INSERT INTO user_tasks (rec_id, queue, role, status)
            SELECT rec_id, 'review', 'store_manager', 'open'
            FROM recommendations
            WHERE approval_status = 'pending'
              AND rec_id NOT IN (SELECT rec_id FROM user_tasks)
        """)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM recommendations")
        print(f"  Lakebase recommendations: {cur.fetchone()['c']:,}")
        cur.execute("SELECT COUNT(*) AS c FROM user_tasks")
        print(f"  Lakebase user_tasks: {cur.fetchone()['c']:,}")

print("=== Phase 8 Complete ===")
