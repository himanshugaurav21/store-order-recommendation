# Store Order Recommendation System

A modular Databricks build for retail store ordering that separates **analytics
(Genie)**, **action (App)**, and **explainability (Canvas)** into connected-but-
distinct experiences — so store teams trust the numbers, approve without friction,
and feed tribal knowledge back into the recommendation loop.

> Built for the Albertsons / RCG engagement on
> `https://8259552655944148.8.gcp.databricks.com`.

## Problem

Store ordering is stuck between rigid system numbers store teams don't trust and
manual overrides driven by undocumented tribal knowledge. This system delivers
trust-through-explainability, friction-free approvals, modular per-role UX, and a
feedback loop that captures real-world operational decisions.

## Architecture

```
Mock CSVs ─► UC Volume (bronze/source_files)
                │  Lakeflow Spark Declarative Pipeline
                ▼
   bronze.*  ─►  silver.*  ─►  gold.* (features, metrics, tribal knowledge)
                                  │
      ┌───────────────────────────┼──────────────────────────────┐
      ▼                           ▼                               ▼
 Genie Space          Recommendation+Reasoning Agent       Vector Search
(certified SQL)        (Model Serving / FM API)         (tribal knowledge)
                                  │                               ▲
                                  ▼ writes state                  │ retrieves
                            Lakebase (Postgres) ──────────────────┘
                                  │
                                  ▼
                  Databricks App — "Store Order Workbench"
         (Review / Approve / Override / Explain / Collaborate)
                                  │ overrides + discussions
                                  └─► back to gold ─► re-feeds agent + VS
```

## Components

| Layer | What it does | Key files |
|---|---|---|
| **Unity Catalog** | Governed model: stores, products, recommendations, overrides, inventory/sales, tribal knowledge. Pilot tags. | `scripts/01_setup_catalog.sh`, `scripts/04_setup_governance.sh` |
| **Mock data** | 12 seeded CSV datasets with injected behavior patterns. | `generate_data.py` |
| **Lakeflow pipeline** | Bronze→Silver→Gold; metrics (override rate, approval latency, confidence, forecast variance, stockout risk, adjustment delta) + explainability features + tribal-knowledge corpus. | `pipeline_notebook.py` |
| **Serving tables** | Liquid-clustered hot tables for the app. | `scripts/05_setup_serving.py` |
| **Vector Search** | Index over tribal notes + override rationale. | `scripts/06_setup_vector_search.sh` |
| **Agent** | 4-step recommendation + reasoning (validate → signals → score → LLM) with MLflow tracing + tribal-knowledge RAG. | `store-order-workbench-app/server/agent.py` |
| **Genie Space** | Certified NL analytics with shared metric definitions. | `scripts/07_setup_genie.py` |
| **Lakebase** | Operational state: recommendations, approvals, discussions, task queues. | `scripts/sql/store_order_rec_schema.sql`, `scripts/08_sync_lakebase.py` |
| **App** | FastAPI + React Store Order Workbench (Dashboard, Workbench, Explainability/Canvas, Discussions) with role-based views. | `store-order-workbench-app/` |

## Genie example questions (all answerable with the seeded data)

- "Show me stores with the highest override rate on produce recommendations in the last 14 days."
- "Which recommendations were approved despite low confidence scores?"
- "Where are store managers consistently increasing orders above the system recommendation for beverage categories?"
- "Show me stores where recommended dairy orders were reduced despite positive sell-through trends."

## Deploy

### Option A — From a Databricks notebook (recommended, any workspace, no local tools)

1. In your workspace: **Repos → Add Repo** and clone this GitHub repo.
2. Open **`deploy_notebook`** on a serverless or running cluster.
3. Set the widgets (catalog, warehouse — blank auto-picks, serving endpoint, app name).
4. **Run All.**

The notebook provisions everything via `spark.sql` + the REST API — catalog, mock
data (serverless `%pip` job), Lakeflow pipeline, serving tables, Vector Search,
the FM probe, and the Databricks App. No CLI / `uv` / `npm` needed: the frontend
is pre-built (`store-order-workbench-app/frontend/dist` is committed). Every phase
is idempotent and re-runnable. *(Genie Space is a 1-minute UI step — see
`scripts/07_setup_genie.py` for the certified tables, instructions, and questions.)*

### Option B — From a local machine (CLI)

```bash
cp config.env.template config.env          # edit DATABRICKS_USER, etc.
databricks auth login --host <workspace-url> --profile store-order-reco
source config.env
bash scripts/deploy_all.sh                 # end-to-end, idempotent
```

`deploy_all.sh` provisions/reuses a warehouse, creates the catalog + Lakebase,
generates data, runs the pipeline, applies governance + serving, sets up Vector
Search + Genie, probes the FM endpoint, syncs Lakebase, and builds + deploys the
app with resource bindings. (To refresh the frontend bundle: `cd
store-order-workbench-app/frontend && npm install && npm run build`.)

### Run phases individually

```bash
bash scripts/01_setup_catalog.sh
bash scripts/02_generate_data.sh
bash scripts/03_deploy_pipeline.sh
bash scripts/04_setup_governance.sh
uv run --with "databricks-connect>=16.4,<17.0" scripts/05_setup_serving.py
bash scripts/06_setup_vector_search.sh
python3 scripts/07_setup_genie.py
# Lakebase provisioning + sync + app are handled by deploy_all.sh
```

## Local development (Databricks Connect in Cursor)

```bash
# Backend
cd store-order-workbench-app
export DATABRICKS_PROFILE=store-order-reco SOR_CATALOG=store_order_rec
export DATABRICKS_WAREHOUSE_ID=<id> LAKEBASE_CONN_STRING="postgres://..."
pip install -r requirements.txt && uvicorn app:app --reload --port 8000

# Frontend
cd frontend && npm install && npm run dev   # proxies /api to :8000
```

## Foundation Model note (GCP)

`SERVING_ENDPOINT` defaults to `databricks-claude-sonnet-4-5`. If Claude FM
endpoints aren't enabled on this GCP workspace, `deploy_all.sh`'s probe warns;
set `SERVING_ENDPOINT=databricks-meta-llama-3-3-70b-instruct` and redeploy.

## Feedback loop

Overrides and discussion messages are persisted in Lakebase and re-surfaced into
`gold.gold_tribal_knowledge` on the next pipeline run, then re-indexed by Vector
Search — so the agent's future recommendations and explanations get richer over
time instead of forcing the same manual conversations every week.
