# Databricks notebook source
# MAGIC %md
# MAGIC # Store Order Recommendation System — One-Notebook Deployer
# MAGIC
# MAGIC Run this **in any Databricks workspace** to provision the whole platform —
# MAGIC Unity Catalog, mock data, the Lakeflow pipeline, serving tables, Vector Search,
# MAGIC and the Databricks App — with no local tooling (no CLI / uv / npm).
# MAGIC
# MAGIC ### How to use
# MAGIC 1. **Repos → Add Repo** → clone this GitHub repo into your workspace.
# MAGIC 2. Open this notebook (`deploy_notebook`) on a **serverless** or running cluster.
# MAGIC 3. Set the widgets at the top (catalog, warehouse, serving endpoint, app name).
# MAGIC 4. **Run All.** Each phase prints its status; the final cell prints the app URL.
# MAGIC
# MAGIC Idempotent — safe to re-run. The frontend is pre-built (`frontend/dist` is
# MAGIC committed), so no `npm` is needed.

# COMMAND ----------

dbutils.widgets.text("catalog", "store_order_rec", "1. Unity Catalog name")
dbutils.widgets.text("warehouse_id", "", "2. SQL Warehouse id (blank = auto-pick)")
dbutils.widgets.text("serving_endpoint", "databricks-claude-sonnet-4-5", "3. Foundation Model endpoint")
dbutils.widgets.text("app_name", "store-order-workbench", "4. Databricks App name")
dbutils.widgets.text("vs_endpoint", "store-order-reco-vs", "5. Vector Search endpoint")
dbutils.widgets.dropdown("deploy_app", "yes", ["yes", "no"], "6. Deploy the App?")

CATALOG = dbutils.widgets.get("catalog").strip()
WAREHOUSE_ID = dbutils.widgets.get("warehouse_id").strip()
SERVING_ENDPOINT = dbutils.widgets.get("serving_endpoint").strip()
APP_NAME = dbutils.widgets.get("app_name").strip()
VS_ENDPOINT = dbutils.widgets.get("vs_endpoint").strip()
VS_INDEX = f"{CATALOG}.gold.tribal_knowledge_vs_index"
DEPLOY_APP = dbutils.widgets.get("deploy_app") == "yes"

import json, time, urllib.request, urllib.error

ctx = dbutils.notebook.entry_point.getDbutils().notebook().getContext()
TOKEN = ctx.apiToken().get()
HOST = ctx.apiUrl().get().rstrip("/")
NB_PATH = ctx.notebookPath().get()
BASE_DIR = NB_PATH.rsplit("/", 1)[0]            # repo root in the workspace
USER = spark.sql("SELECT current_user()").collect()[0][0]
print(f"Host: {HOST}\nRepo dir: {BASE_DIR}\nUser: {USER}\nCatalog: {CATALOG}")

def rest(method, path, body=None, base=None):
    url = (base or HOST) + path
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else None, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read() or "{}")
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "_body": e.read().decode()[:400]}

# COMMAND ----------
# MAGIC %md ## Phase 1 — Unity Catalog: catalog, schemas, volume, tags

# COMMAND ----------

spark.sql(f"CREATE CATALOG IF NOT EXISTS {CATALOG}")
for sch in ["bronze", "silver", "gold", "serving"]:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{sch}")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {CATALOG}.bronze.source_files")
try:
    spark.sql(f"ALTER CATALOG {CATALOG} SET TAGS ('program'='store-order-reco','rollout'='pilot')")
except Exception as e:
    print("tag (non-fatal):", str(e)[:120])
print("✓ catalog + schemas + volume ready")

# COMMAND ----------
# MAGIC %md ## Phase 2 — Generate mock data (serverless notebook, %pip on cluster)

# COMMAND ----------

dbutils.notebook.run(f"{BASE_DIR}/scripts/data_gen_notebook", 3600, {"catalog": CATALOG})
print("✓ 12 mock datasets written to the bronze volume")

# COMMAND ----------
# MAGIC %md ## Phase 3 — Lakeflow Declarative Pipeline (create + full refresh)

# COMMAND ----------

PIPELINE_NAME = f"{CATALOG}-pipeline"
NB = f"{BASE_DIR}/pipeline_notebook"
# Find existing pipeline by name, else create.
existing = rest("GET", "/api/2.0/pipelines?max_results=100")
pid = ""
for p in (existing.get("statuses") or []):
    if p.get("name") == PIPELINE_NAME:
        pid = p.get("pipeline_id"); break
if not pid:
    res = rest("POST", "/api/2.0/pipelines", {
        "name": PIPELINE_NAME, "catalog": CATALOG, "target": "gold",
        "serverless": True, "continuous": False, "channel": "CURRENT",
        "libraries": [{"notebook": {"path": NB}}],
        "configuration": {"pipeline.volume_base": f"/Volumes/{CATALOG}/bronze/source_files"}})
    pid = res.get("pipeline_id", "")
    print("created pipeline:", pid, res.get("_body", ""))
else:
    print("reusing pipeline:", pid)
assert pid, "pipeline not created"

upd = rest("POST", f"/api/2.0/pipelines/{pid}/updates", {"full_refresh": True})
print("update started:", upd.get("update_id", upd.get("_body")))
for i in range(120):
    d = rest("GET", f"/api/2.0/pipelines/{pid}")
    lu = (d.get("latest_updates") or [{}])[0]
    st = lu.get("state", "")
    print(f"[{i}] {st}")
    if st == "COMPLETED": break
    if st in ("FAILED", "CANCELED"): raise Exception(f"pipeline {st}")
    time.sleep(15)
print("✓ pipeline COMPLETED")

# COMMAND ----------
# MAGIC %md ## Phase 4 — Serving tables + governance tags (spark.sql)

# COMMAND ----------

spark.sql(f"""CREATE OR REPLACE TABLE {CATALOG}.serving.active_recommendations
 CLUSTER BY (store_id, approval_status) AS
 SELECT m.rec_id, m.store_id, m.store_name, m.region, m.district, m.store_format, m.pilot_flag,
  m.sku_id, m.sku_name, m.department, m.category, m.rec_date,
  CAST(m.recommended_qty AS INT) recommended_qty, m.forecast_units,
  CAST(m.on_hand_units AS INT) on_hand_units, m.days_of_supply, m.confidence_score, m.confidence_tier,
  m.forecast_variance, m.stockout_risk_score, m.recent_sell_through,
  CAST(m.case_pack AS INT) case_pack, CAST(m.shelf_capacity AS INT) shelf_capacity, m.retail_price,
  m.explanation_summary, CAST(m.override_qty AS INT) override_qty,
  COALESCE(m.approval_status,'pending') approval_status,
  CAST(NULL AS STRING) assigned_to, CURRENT_TIMESTAMP() updated_ts
 FROM {CATALOG}.gold.gold_recommendation_metrics m""")

spark.sql(f"""CREATE OR REPLACE TABLE {CATALOG}.serving.recommendation_explain CLUSTER BY (rec_id) AS
 SELECT rec_id, store_id, store_name, sku_id, sku_name, department, category, recommended_qty,
  forecast_units, on_hand_units, on_order_units, days_of_supply, confidence_score, confidence_tier,
  forecast_variance, avg_weekly_units_recent, recent_sell_through, velocity_trend,
  stockout_events_60d, lost_sales_units_60d, stockout_risk_score, drivers_json, explanation_summary
 FROM {CATALOG}.gold.gold_recommendation_features""")

for ddl in [
  f"CREATE TABLE IF NOT EXISTS {CATALOG}.serving.rec_audit (audit_id STRING, rec_id STRING, action STRING, final_qty INT, reason_code STRING, comment STRING, actor STRING, actor_role STRING, created_ts TIMESTAMP)",
  f"CREATE TABLE IF NOT EXISTS {CATALOG}.serving.discussion_threads (thread_id STRING, scope_type STRING, scope_id STRING, rec_id STRING, department STRING, store_segment STRING, title STRING, created_by STRING, created_ts TIMESTAMP)",
  f"CREATE TABLE IF NOT EXISTS {CATALOG}.serving.discussion_messages (message_id STRING, thread_id STRING, rec_id STRING, author STRING, author_role STRING, body STRING, created_ts TIMESTAMP)",
  f"CREATE OR REPLACE TABLE {CATALOG}.serving.tribal_knowledge_idx TBLPROPERTIES (delta.enableChangeDataFeed=true) AS SELECT knowledge_id, source_type, store_id, store_name, region, department, sku_id, content, author, search_text FROM {CATALOG}.gold.gold_tribal_knowledge",
]:
    spark.sql(ddl)
for tag in [
  f"ALTER TABLE {CATALOG}.gold.gold_recommendation_features SET TAGS ('high_impact_categories'='Produce,Beverage,Dairy','segment'='pilot-stores')",
  f"ALTER TABLE {CATALOG}.gold.gold_recommendation_metrics SET TAGS ('certified'='true')",
  f"ALTER TABLE {CATALOG}.gold.gold_store_category_summary SET TAGS ('certified'='true')"]:
    try: spark.sql(tag)
    except Exception as e: print("tag (non-fatal):", str(e)[:100])
print("✓ serving tables + governance tags")

# COMMAND ----------
# MAGIC %md ## Phase 5 — Vector Search (endpoint + index over tribal knowledge)

# COMMAND ----------

rest("POST", "/api/2.0/vector-search/endpoints", {"name": VS_ENDPOINT, "endpoint_type": "STANDARD"})
for i in range(30):
    s = rest("GET", f"/api/2.0/vector-search/endpoints/{VS_ENDPOINT}").get("endpoint_status", {}).get("state", "")
    print(f"[{i}] endpoint {s}")
    if s == "ONLINE": break
    time.sleep(10)
idx = rest("POST", "/api/2.0/vector-search/indexes", {
    "name": VS_INDEX, "endpoint_name": VS_ENDPOINT, "primary_key": "knowledge_id",
    "index_type": "DELTA_SYNC",
    "delta_sync_index_spec": {
        "source_table": f"{CATALOG}.serving.tribal_knowledge_idx", "pipeline_type": "TRIGGERED",
        "embedding_source_columns": [{"name": "search_text", "embedding_model_endpoint_name": "databricks-gte-large-en"}],
        "columns_to_sync": ["knowledge_id","source_type","store_id","store_name","region","department","sku_id","content","author"]}})
print("✓ vector search:", idx.get("name", idx.get("_body", "requested")))

# COMMAND ----------
# MAGIC %md ## Phase 6 — Probe Foundation Model endpoint

# COMMAND ----------

probe = rest("POST", f"/serving-endpoints/{SERVING_ENDPOINT}/invocations",
             {"messages": [{"role": "user", "content": "ping"}], "max_tokens": 4})
if probe.get("choices"):
    print(f"✓ {SERVING_ENDPOINT} reachable")
else:
    print(f"⚠ {SERVING_ENDPOINT} probe failed: {probe.get('_body','')[:160]}")
    print("  Set the serving_endpoint widget to an available chat endpoint (e.g. databricks-meta-llama-3-3-70b-instruct) and re-run.")

# COMMAND ----------
# MAGIC %md ## Phase 7 — Deploy the Databricks App (pre-built frontend, no npm)

# COMMAND ----------

if not DEPLOY_APP:
    print("Skipping app deploy (deploy_app=no).")
else:
    # Pick a warehouse if none supplied (app needs one for analytics queries).
    wh = WAREHOUSE_ID
    if not wh:
        whs = rest("GET", "/api/2.0/sql/warehouses").get("warehouses", [])
        wh = whs[0]["id"] if whs else ""
        print("auto-picked warehouse:", wh)
    assert wh, "No SQL warehouse available — set the warehouse_id widget."

    app_ws_dir = f"{BASE_DIR}/store-order-workbench-app"
    app_root = f"/Workspace{app_ws_dir}"

    # Unpack the prebuilt frontend (no npm needed). dist.tgz contains dist/...
    import os, tarfile
    tgz = f"{app_root}/frontend/dist.tgz"
    if os.path.exists(tgz) and not os.path.exists(f"{app_root}/frontend/dist/index.html"):
        with tarfile.open(tgz) as t:
            t.extractall(f"{app_root}/frontend")
        print("extracted prebuilt frontend from dist.tgz")
    assert os.path.exists(f"{app_root}/frontend/dist/index.html"), "frontend dist missing and dist.tgz not found"

    app_file = f"{app_root}/app.yaml"
    app_yaml = f"""command:
  - "python"
  - "-m"
  - "uvicorn"
  - "app:app"
  - "--host"
  - "0.0.0.0"
  - "--port"
  - "8000"
env:
  - name: SERVING_ENDPOINT
    value: "{SERVING_ENDPOINT}"
  - name: SOR_CATALOG
    value: "{CATALOG}"
  - name: DATABRICKS_WAREHOUSE_ID
    value: "{wh}"
  - name: VS_INDEX_NAME
    value: "{VS_INDEX}"
  - name: GENIE_SPACE_ID
    value: ""
"""
    with open(app_file, "w") as f:
        f.write(app_yaml)
    print("wrote", app_file)

    # Create app with warehouse + serving-endpoint resources (idempotent).
    rest("POST", "/api/2.0/apps", {
        "name": APP_NAME, "description": "Store Order Workbench",
        "resources": [
            {"name": "sor_warehouse", "sql_warehouse": {"id": wh, "permission": "CAN_USE"}},
            {"name": "sor_llm", "serving_endpoint": {"name": SERVING_ENDPOINT, "permission": "CAN_QUERY"}}]})
    # Wait for the app SP, then grant catalog access.
    sp = ""
    for _ in range(12):
        sp = rest("GET", f"/api/2.0/apps/{APP_NAME}").get("service_principal_client_id", "")
        if sp: break
        time.sleep(5)
    if sp:
        for g in [f"GRANT USE CATALOG ON CATALOG `{CATALOG}` TO `{sp}`"] + \
                 [f"GRANT USE SCHEMA ON SCHEMA `{CATALOG}`.`{s}` TO `{sp}`" for s in ["gold","serving"]] + \
                 [f"GRANT SELECT ON SCHEMA `{CATALOG}`.`{s}` TO `{sp}`" for s in ["gold","serving"]] + \
                 [f"GRANT MODIFY ON SCHEMA `{CATALOG}`.serving TO `{sp}`"]:
            try: spark.sql(g)
            except Exception as e: print("grant (non-fatal):", str(e)[:90])
    dep = rest("POST", f"/api/2.0/apps/{APP_NAME}/deployments", {"source_code_path": app_ws_dir})
    print("deploy:", dep.get("deployment_id", dep.get("_body", "")))
    url = ""
    for i in range(40):
        a = rest("GET", f"/api/2.0/apps/{APP_NAME}")
        st = a.get("app_status", {}).get("state", ""); url = a.get("url", "")
        print(f"[{i}] app {st}")
        if st == "RUNNING": break
        time.sleep(15)
    print("✓ App URL:", url)

# COMMAND ----------
# MAGIC %md
# MAGIC ## Done
# MAGIC - **Genie** (optional): create a Genie Space in the UI over `gold.gold_recommendation_metrics`,
# MAGIC   `gold_store_category_summary`, `gold_recommendation_features` — see `scripts/07_setup_genie.py`
# MAGIC   for the certified instructions + sample questions.
# MAGIC - Re-run any phase independently; all steps are idempotent.

# COMMAND ----------

print("DEPLOYMENT COMPLETE")
print(f"  Catalog:  {CATALOG}")
print(f"  Pipeline: {CATALOG}-pipeline")
print(f"  VS index: {VS_INDEX}")
print(f"  App:      {APP_NAME}" + ("" if DEPLOY_APP else " (skipped)"))
