# Databricks notebook source
# MAGIC %md
# MAGIC # Lakebase setup + sync (runs on serverless)
# MAGIC Applies the operational Postgres schema to the Lakebase database, then syncs
# MAGIC `serving.active_recommendations` into the `recommendations` table and seeds task queues.

# COMMAND ----------
# MAGIC %pip install "psycopg[binary]>=3.2"
# COMMAND ----------
dbutils.library.restartPython()

# COMMAND ----------

CATALOG = "store_order_rec"
INSTANCE = "store-order-reco-lakebase"
DATABASE = "store_order_rec"

import time, json, urllib.request, urllib.error

ctx = dbutils.notebook.entry_point.getDbutils().notebook().getContext()
TOKEN = ctx.apiToken().get()
host = ctx.apiUrl().get().rstrip("/")
PGUSER = spark.sql("SELECT current_user()").collect()[0][0]

def rest(method, path, body=None):
    req = urllib.request.Request(f"{host}{path}",
        data=json.dumps(body).encode() if body is not None else None, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "_body": e.read().decode()[:300]}

# Wait for the instance to be AVAILABLE, then grab its read/write DNS (REST).
PGHOST = None
for _ in range(60):
    inst = rest("GET", f"/api/2.0/database/instances/{INSTANCE}")
    state = inst.get("state")
    print("instance state:", state, inst.get("_body", ""))
    if state == "AVAILABLE":
        PGHOST = inst.get("read_write_dns"); break
    time.sleep(20)
assert PGHOST, f"instance not AVAILABLE: {inst}"
print("Lakebase host:", PGHOST, "| user:", PGUSER)

# Register/create the Postgres database (idempotent) via REST so we don't depend
# on the local CLI. Ignore "already exists".
try:
    req = urllib.request.Request(
        f"{host}/api/2.0/database/catalogs",
        data=json.dumps({"name": DATABASE, "database_instance_name": INSTANCE,
                         "create_database_if_not_exists": True}).encode(),
        method="POST")
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as r:
        print("database catalog:", r.read().decode()[:200])
except Exception as e:
    print("database catalog create (non-fatal):", str(e)[:200])

import psycopg
from psycopg.rows import dict_row
conninfo = f"host={PGHOST} port=5432 dbname={DATABASE} user={PGUSER} password={TOKEN} sslmode=require"

DDL = r"""
CREATE TABLE IF NOT EXISTS recommendations (
    rec_id TEXT PRIMARY KEY, store_id TEXT NOT NULL, store_name TEXT, region TEXT,
    department TEXT, category TEXT, sku_id TEXT NOT NULL, sku_name TEXT, rec_date DATE,
    recommended_qty INTEGER NOT NULL, override_qty INTEGER, confidence_score NUMERIC,
    confidence_tier TEXT, stockout_risk_score NUMERIC, approval_status TEXT NOT NULL DEFAULT 'pending',
    explanation_summary TEXT, assigned_to TEXT, pilot_flag BOOLEAN DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_rec_store ON recommendations(store_id);
CREATE INDEX IF NOT EXISTS idx_rec_status ON recommendations(approval_status);
CREATE INDEX IF NOT EXISTS idx_rec_dept ON recommendations(department);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id BIGSERIAL PRIMARY KEY, rec_id TEXT NOT NULL REFERENCES recommendations(rec_id) ON DELETE CASCADE,
    action TEXT NOT NULL, final_qty INTEGER, reason_code TEXT, comment TEXT, actor TEXT NOT NULL,
    actor_role TEXT NOT NULL DEFAULT 'store_manager', created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_approvals_rec ON approvals(rec_id);
CREATE TABLE IF NOT EXISTS discussion_threads (
    thread_id BIGSERIAL PRIMARY KEY, scope_type TEXT NOT NULL, scope_id TEXT NOT NULL, rec_id TEXT,
    department TEXT, store_segment TEXT, title TEXT, created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_threads_scope ON discussion_threads(scope_type, scope_id);
CREATE TABLE IF NOT EXISTS discussion_messages (
    message_id BIGSERIAL PRIMARY KEY, thread_id BIGINT NOT NULL REFERENCES discussion_threads(thread_id) ON DELETE CASCADE,
    rec_id TEXT, author TEXT NOT NULL, author_role TEXT NOT NULL DEFAULT 'store_manager', body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON discussion_messages(thread_id);
CREATE TABLE IF NOT EXISTS user_tasks (
    task_id BIGSERIAL PRIMARY KEY, rec_id TEXT NOT NULL, assigned_to TEXT, queue TEXT NOT NULL DEFAULT 'review',
    role TEXT NOT NULL DEFAULT 'store_manager', status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON user_tasks(assigned_to, queue);
"""

with psycopg.connect(conninfo, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute(DDL)
print("DDL applied")

# COMMAND ----------

rows = spark.table(f"{CATALOG}.serving.active_recommendations").limit(5000).toPandas().to_dict("records")
print(f"read {len(rows)} rows from serving.active_recommendations")

UPSERT = """
INSERT INTO recommendations
 (rec_id, store_id, store_name, region, department, category, sku_id, sku_name, rec_date,
  recommended_qty, override_qty, confidence_score, confidence_tier, stockout_risk_score,
  approval_status, explanation_summary, pilot_flag, updated_at)
VALUES (%(rec_id)s,%(store_id)s,%(store_name)s,%(region)s,%(department)s,%(category)s,%(sku_id)s,
  %(sku_name)s,%(rec_date)s,%(recommended_qty)s,%(override_qty)s,%(confidence_score)s,
  %(confidence_tier)s,%(stockout_risk_score)s,%(approval_status)s,%(explanation_summary)s,
  %(pilot_flag)s,CURRENT_TIMESTAMP)
ON CONFLICT (rec_id) DO UPDATE SET recommended_qty=EXCLUDED.recommended_qty,
  confidence_score=EXCLUDED.confidence_score, confidence_tier=EXCLUDED.confidence_tier,
  stockout_risk_score=EXCLUDED.stockout_risk_score, explanation_summary=EXCLUDED.explanation_summary,
  updated_at=CURRENT_TIMESTAMP;
"""

def clean(r):
    import math
    def s(v): return None if v is None or (isinstance(v, float) and math.isnan(v)) else v
    return {"rec_id": r["rec_id"], "store_id": r["store_id"], "store_name": s(r.get("store_name")),
        "region": s(r.get("region")), "department": s(r.get("department")), "category": s(r.get("category")),
        "sku_id": r["sku_id"], "sku_name": s(r.get("sku_name")),
        "rec_date": str(r["rec_date"]) if r.get("rec_date") is not None else None,
        "recommended_qty": int(r.get("recommended_qty") or 0),
        "override_qty": int(r["override_qty"]) if r.get("override_qty") is not None and not (isinstance(r["override_qty"], float) and math.isnan(r["override_qty"])) else None,
        "confidence_score": float(r.get("confidence_score") or 0), "confidence_tier": s(r.get("confidence_tier")),
        "stockout_risk_score": float(r.get("stockout_risk_score") or 0),
        "approval_status": r.get("approval_status") or "pending",
        "explanation_summary": s(r.get("explanation_summary")), "pilot_flag": bool(r.get("pilot_flag"))}

with psycopg.connect(conninfo, autocommit=False, row_factory=dict_row) as conn:
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(UPSERT, clean(r))
        cur.execute("""INSERT INTO user_tasks (rec_id, queue, role, status)
                       SELECT rec_id,'review','store_manager','open' FROM recommendations
                       WHERE approval_status='pending' AND rec_id NOT IN (SELECT rec_id FROM user_tasks)""")
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) c FROM recommendations"); print("recommendations:", cur.fetchone()["c"])
        cur.execute("SELECT COUNT(*) c FROM user_tasks"); print("user_tasks:", cur.fetchone()["c"])
print("LAKEBASE_SYNC_COMPLETE")
