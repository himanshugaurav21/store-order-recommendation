#!/usr/bin/env bash
# Serving tables via SQL statements API (no databricks-connect / PyPI needed).
set -euo pipefail
WH=cf341c6459383439
P="-p store-order-reco"
CAT=store_order_rec

runsql() {
  databricks api post /api/2.0/sql/statements $P --json "{\"warehouse_id\":\"$WH\",\"statement\":$(python3 -c "import json,sys;print(json.dumps(sys.argv[1]))" "$1"),\"wait_timeout\":\"50s\"}" \
    | python3 -c "import sys,json;d=json.load(sys.stdin);s=d.get('status',{}).get('state','?');print('  ',s, d.get('status',{}).get('error',{}).get('message','') if s=='FAILED' else '')"
}

echo "=== serving.active_recommendations ==="
runsql "CREATE OR REPLACE TABLE ${CAT}.serving.active_recommendations CLUSTER BY (store_id, approval_status) AS
SELECT m.rec_id, m.store_id, m.store_name, m.region, m.district, m.store_format, m.pilot_flag,
  m.sku_id, m.sku_name, m.department, m.category, m.rec_date,
  CAST(m.recommended_qty AS INT) AS recommended_qty, m.forecast_units,
  CAST(m.on_hand_units AS INT) AS on_hand_units, m.days_of_supply, m.confidence_score,
  m.confidence_tier, m.forecast_variance, m.stockout_risk_score, m.recent_sell_through,
  CAST(m.case_pack AS INT) AS case_pack, CAST(m.shelf_capacity AS INT) AS shelf_capacity,
  m.retail_price, m.explanation_summary, CAST(m.override_qty AS INT) AS override_qty,
  COALESCE(m.approval_status,'pending') AS approval_status,
  CAST(NULL AS STRING) AS assigned_to, CURRENT_TIMESTAMP() AS updated_ts
FROM ${CAT}.gold.gold_recommendation_metrics m"

echo "=== serving.recommendation_explain ==="
runsql "CREATE OR REPLACE TABLE ${CAT}.serving.recommendation_explain CLUSTER BY (rec_id) AS
SELECT rec_id, store_id, store_name, sku_id, sku_name, department, category, recommended_qty,
  forecast_units, on_hand_units, on_order_units, days_of_supply, confidence_score, confidence_tier,
  forecast_variance, avg_weekly_units_recent, recent_sell_through, velocity_trend,
  stockout_events_60d, lost_sales_units_60d, stockout_risk_score, drivers_json, explanation_summary
FROM ${CAT}.gold.gold_recommendation_features"

echo "=== row counts ==="
runsql "SELECT COUNT(*) FROM ${CAT}.serving.active_recommendations"
runsql "SELECT COUNT(*) FROM ${CAT}.serving.recommendation_explain"
echo "=== governance tags ==="
runsql "ALTER TABLE ${CAT}.gold.gold_recommendation_features SET TAGS ('high_impact_categories'='Produce,Beverage,Dairy','segment'='pilot-stores')"
runsql "ALTER TABLE ${CAT}.gold.gold_recommendation_metrics SET TAGS ('certified'='true')"
runsql "ALTER TABLE ${CAT}.gold.gold_store_category_summary SET TAGS ('certified'='true')"
echo "=== serving SQL complete ==="
