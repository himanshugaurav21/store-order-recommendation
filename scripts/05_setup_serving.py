#!/usr/bin/env python3
"""
Phase 5: Serving Layer Setup
Liquid-clustered serving tables for the Store Order Workbench app hot path.

Run:
  source config.env
  uv run --with "databricks-connect>=16.4,<17.0" scripts/05_setup_serving.py
"""

import os

CATALOG = os.environ.get("SOR_CATALOG", "store_order_rec")
PROFILE = os.environ.get("DATABRICKS_PROFILE", "DEFAULT")
os.environ["DATABRICKS_CONFIG_PROFILE"] = PROFILE

from databricks.connect import DatabricksSession

spark = DatabricksSession.builder.serverless().getOrCreate()

print("=== Phase 5: Serving Layer Setup ===")
print(f"  Catalog: {CATALOG}")

# 1. active_recommendations — current operational state per recommendation.
print("\n--- Creating serving.active_recommendations ---")
spark.sql(f"""
    CREATE TABLE IF NOT EXISTS {CATALOG}.serving.active_recommendations (
        rec_id STRING, store_id STRING, store_name STRING, region STRING,
        district STRING, store_format STRING, pilot_flag BOOLEAN,
        sku_id STRING, sku_name STRING, department STRING, category STRING,
        rec_date DATE, recommended_qty INT, forecast_units DOUBLE,
        on_hand_units INT, days_of_supply DOUBLE, confidence_score DOUBLE,
        confidence_tier STRING, forecast_variance DOUBLE, stockout_risk_score DOUBLE,
        recent_sell_through DOUBLE, case_pack INT, shelf_capacity INT,
        retail_price DOUBLE, explanation_summary STRING,
        override_qty INT, approval_status STRING, assigned_to STRING,
        updated_ts TIMESTAMP
    )
    CLUSTER BY (store_id, approval_status)
""")
spark.sql(f"TRUNCATE TABLE {CATALOG}.serving.active_recommendations")
spark.sql(f"""
    INSERT INTO {CATALOG}.serving.active_recommendations
    SELECT
        m.rec_id, m.store_id, m.store_name, m.region, m.district, m.store_format,
        m.pilot_flag, m.sku_id, m.sku_name, m.department, m.category, m.rec_date,
        CAST(m.recommended_qty AS INT), m.forecast_units, CAST(m.on_hand_units AS INT),
        m.days_of_supply, m.confidence_score, m.confidence_tier, m.forecast_variance,
        m.stockout_risk_score, m.recent_sell_through, CAST(m.case_pack AS INT),
        CAST(m.shelf_capacity AS INT), m.retail_price, m.explanation_summary,
        CAST(m.override_qty AS INT),
        COALESCE(m.approval_status, 'pending') AS approval_status,
        NULL AS assigned_to, CURRENT_TIMESTAMP() AS updated_ts
    FROM {CATALOG}.gold.gold_recommendation_metrics m
""")
cnt = spark.sql(f"SELECT COUNT(*) c FROM {CATALOG}.serving.active_recommendations").collect()[0]["c"]
print(f"  {cnt:,} active recommendations loaded")

# 2. recommendation_explain — driver breakdown for the Canvas explainability page.
print("\n--- Creating serving.recommendation_explain ---")
spark.sql(f"DROP TABLE IF EXISTS {CATALOG}.serving.recommendation_explain")
spark.sql(f"""
    CREATE TABLE {CATALOG}.serving.recommendation_explain
    CLUSTER BY (rec_id)
    AS SELECT
        rec_id, store_id, store_name, sku_id, sku_name, department, category,
        recommended_qty, forecast_units, on_hand_units, on_order_units,
        days_of_supply, confidence_score, confidence_tier, forecast_variance,
        avg_weekly_units_recent, recent_sell_through, velocity_trend,
        stockout_events_60d, lost_sales_units_60d, stockout_risk_score,
        drivers_json, explanation_summary
    FROM {CATALOG}.gold.gold_recommendation_features
""")
cnt2 = spark.sql(f"SELECT COUNT(*) c FROM {CATALOG}.serving.recommendation_explain").collect()[0]["c"]
print(f"  {cnt2:,} explainability rows loaded")

spark.stop()
print("\n=== Phase 5 Complete ===")
