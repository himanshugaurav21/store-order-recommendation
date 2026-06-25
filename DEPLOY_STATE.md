# Deploy State — DEPLOYED & VERIFIED (2026-06-23)

Profile: `store-order-reco` · Workspace: `https://8259552655944148.8.gcp.databricks.com`
Catalog: `store_order_rec` · Warehouse: `cf341c6459383439`

## Live & verified
- **UC**: catalog + bronze/silver/gold/serving + volume. ✅
- **Data**: 12 mock datasets (serverless job `sor-data-gen`). ✅
- **Pipeline** `store-order-reco-pipeline` (`cc18a9ec-e1aa-421b-96d0-5fbe7e3b8238`) COMPLETED → gold: features 6,234 / metrics 6,234 / store-cat summary 175 / tribal 1,729. ✅
- **Serving tables**: active_recommendations, recommendation_explain, rec_audit, discussion_threads, discussion_messages, tribal_knowledge_idx. ✅
- **Vector Search**: endpoint `store-order-reco-vs` + index `store_order_rec.gold.tribal_knowledge_vs_index` — ready=True, 1,729 rows, ONLINE. ✅
- **FM**: `databricks-claude-sonnet-4-5` verified (agent uses it, fallback=False). ✅
- **App (RUNNING)**: https://store-order-workbench-8259552655944148.gcp.databricksapps.com  ✅
  - SP `c35412cf-5f64-4e5e-aa43-59d91200ee77` granted catalog SELECT + serving MODIFY.
  - Verified: dashboard (override 22.6%, Produce 61.9%), recommendations list, Canvas explain, agent reasoning (Claude + 4 VS tribal hits), override+audit, approve, discussions create+reply.

## Caveats / not via API
- **Genie space**: create API requires an internal `serialized_space` proto — not hand-authorable. CREATE IN UI: New Genie Space → warehouse `cf341c6459383439` → add tables `store_order_rec.gold.gold_recommendation_metrics`, `gold_store_category_summary`, `gold_recommendation_features` → paste the instructions + 4 sample questions from `scripts/07_setup_genie.py`. Underlying SQL verified to answer all example questions.
- **Lakebase**: instance `store-order-reco-lakebase` was created but the workspace Database management API returned 503s during deploy. Operational store was pivoted to UC `serving.*` Delta tables (server/store.py). To switch back when the API recovers: run `scripts/lakebase_setup_notebook.py` (job), then point routes at `server/lakebase.py` and add the DB resource in `scripts/09_deploy_app.sh`.

## Operational notes
- App env is set with literal values in `store-order-workbench-app/app.yaml` (Databricks Apps does NOT substitute `${...}`).
- Frontend `dist/` built offline via sibling `perpetual-inventory` node_modules (sandbox blocks npm registry).
- Data-gen, serving, lakebase steps run as serverless notebooks (sandbox blocks PyPI) — see `scripts/data_gen_notebook.py`, `scripts/lakebase_setup_notebook.py`, `scripts/run_serving_sql.sh`.
