# Databricks notebook source
# MAGIC %md
# MAGIC # Store Order Recommendation System - Lakeflow Declarative Pipeline
# MAGIC Bronze → Silver → Gold medallion for store order recommendations, overrides,
# MAGIC and explainability.
# MAGIC
# MAGIC **Bronze**: Raw ingestion from Volume CSVs (12 tables)
# MAGIC **Silver**: Enriched recommendations, override behavior, sales velocity
# MAGIC **Gold**: Recommendation features (explainability-ready), metrics, store/category
# MAGIC          summaries, and the tribal-knowledge corpus for Vector Search.

# COMMAND ----------

import dlt
from pyspark.sql import functions as F
from pyspark.sql.window import Window

VOLUME_BASE = spark.conf.get(
    "pipeline.volume_base", "/Volumes/store_order_rec/bronze/source_files"
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Bronze Layer - Raw Ingestion from Volume

# COMMAND ----------

def _bronze(name, pk):
    @dlt.table(name=f"bronze_{name}", comment=f"Raw {name}",
               table_properties={"quality": "bronze"})
    @dlt.expect_or_drop(f"valid_{pk}", f"{pk} IS NOT NULL")
    def _t():
        # Polars writes RFC-4180 CSV (internal quotes doubled, e.g. ""). Tell Spark
        # the escape char is " and allow multiline so JSON/text columns containing
        # commas and quotes (e.g. drivers_json) are not split/corrupted on read.
        return (spark.read
                .option("header", "true").option("inferSchema", "true")
                .option("quote", "\"").option("escape", "\"").option("multiLine", "true")
                .csv(f"{VOLUME_BASE}/{name}"))
    return _t

bronze_store_master            = _bronze("store_master", "store_id")
bronze_product_master          = _bronze("product_master", "sku_id")
bronze_order_recommendations   = _bronze("order_recommendations", "rec_id")
bronze_historical_orders       = _bronze("historical_orders", "order_id")
bronze_actual_sales            = _bronze("actual_sales", "store_id")
bronze_inventory_positions     = _bronze("inventory_positions", "store_id")
bronze_stockouts               = _bronze("stockouts", "store_id")
bronze_promotions              = _bronze("promotions", "promo_id")
bronze_local_events            = _bronze("local_events", "event_id")
bronze_recommendation_overrides = _bronze("recommendation_overrides", "override_id")
bronze_tribal_knowledge_notes  = _bronze("tribal_knowledge_notes", "note_id")
bronze_peer_discussions        = _bronze("peer_discussions", "message_id")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Silver Layer - Enriched & Calculated

# COMMAND ----------

@dlt.table(
    name="silver_sales_velocity",
    comment="Recent vs trailing sales velocity and sell-through per store-sku",
    table_properties={"quality": "silver"},
)
def silver_sales_velocity():
    sales = dlt.read("bronze_actual_sales").withColumn(
        "week_ending", F.col("week_ending").cast("date"))
    w = Window.partitionBy("store_id", "sku_id").orderBy(F.desc("week_ending"))
    ranked = sales.withColumn("wk_rank", F.row_number().over(w))
    return (
        ranked.groupBy("store_id", "sku_id").agg(
            F.avg(F.when(F.col("wk_rank") <= 3, F.col("units_sold"))).alias("avg_weekly_units_recent"),
            F.avg("units_sold").alias("avg_weekly_units_trailing"),
            F.avg(F.when(F.col("wk_rank") <= 3, F.col("sell_through_pct"))).alias("recent_sell_through"),
            F.max("week_ending").alias("last_sales_week"),
        )
        .withColumn("velocity_trend",
                    F.round((F.col("avg_weekly_units_recent") - F.col("avg_weekly_units_trailing")) /
                            F.greatest(F.col("avg_weekly_units_trailing"), F.lit(0.1)), 3))
    )

# COMMAND ----------

@dlt.table(
    name="silver_recommendations_enriched",
    comment="Recommendations joined to product, store, inventory, sales, promo/event signals",
    table_properties={"quality": "silver"},
)
@dlt.expect_or_drop("valid_rec", "rec_id IS NOT NULL")
def silver_recommendations_enriched():
    recs = dlt.read("bronze_order_recommendations")
    prod = dlt.read("bronze_product_master")
    stores = dlt.read("bronze_store_master")
    inv = dlt.read("bronze_inventory_positions")
    vel = dlt.read("silver_sales_velocity")

    return (
        recs
        .join(prod.select("sku_id", "sku_name", "department", "category", "brand",
                          "perishability", "retail_price", "case_pack", "shelf_capacity"),
              on="sku_id", how="left")
        .join(stores.select("store_id", "store_name", "banner", "region", "district",
                            "store_format", "pilot_flag"),
              on="store_id", how="left")
        # on_hand_units already comes from the recommendation feed; take only the
        # extra inventory columns here to avoid a duplicate column.
        .join(inv.select("store_id", "sku_id", "on_order_units", "days_of_supply"),
              on=["store_id", "sku_id"], how="left")
        .join(vel.select("store_id", "sku_id", "avg_weekly_units_recent",
                         "recent_sell_through", "velocity_trend"),
              on=["store_id", "sku_id"], how="left")
        # forecast variance: how far the forecast sits from realized weekly demand
        .withColumn("forecast_variance",
                    F.round((F.col("forecast_units") - F.coalesce(F.col("avg_weekly_units_recent"), F.lit(0))) /
                            F.greatest(F.coalesce(F.col("avg_weekly_units_recent"), F.lit(0)), F.lit(0.1)), 3))
        .withColumn("low_confidence_flag", F.col("confidence_score") < 0.5)
    )

# COMMAND ----------

@dlt.table(
    name="silver_override_behavior",
    comment="Override events joined to recommendations: direction, magnitude, latency",
    table_properties={"quality": "silver"},
)
def silver_override_behavior():
    ov = dlt.read("bronze_recommendation_overrides")
    enr = dlt.read("silver_recommendations_enriched")

    return (
        ov
        .withColumn("override_ts", F.col("override_ts").cast("timestamp"))
        .withColumn("rec_date", F.col("rec_date").cast("date"))
        .join(enr.select("rec_id", "department", "category", "store_name", "region",
                         "store_format", "pilot_flag", "recent_sell_through",
                         "perishability"),
              on="rec_id", how="left")
        .withColumn("override_direction",
                    F.when(F.col("delta_qty") > 0, "increase")
                     .when(F.col("delta_qty") < 0, "decrease").otherwise("none"))
        .withColumn("abs_delta_qty", F.abs(F.col("delta_qty")))
        # approval latency in hours from rec_date to override timestamp
        .withColumn("approval_latency_hours",
                    F.round((F.col("override_ts").cast("long") -
                             F.col("rec_date").cast("timestamp").cast("long")) / 3600.0, 1))
        .withColumn("approved_despite_low_confidence",
                    (F.col("confidence_score") < 0.5) & (F.col("approval_status") == "approved"))
        .withColumn("days_since_override",
                    F.datediff(F.current_date(), F.to_date("override_ts")))
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Gold Layer - Features, Metrics, Summaries, Knowledge

# COMMAND ----------

@dlt.table(
    name="gold_recommendation_features",
    comment="Per-recommendation explainability features: drivers, confidence, risk signals",
    table_properties={"quality": "gold"},
)
def gold_recommendation_features():
    enr = dlt.read("silver_recommendations_enriched")
    stk = (dlt.read("bronze_stockouts")
           .groupBy("store_id", "sku_id")
           .agg(F.count("*").alias("stockout_events_60d"),
                F.sum("lost_sales_units").alias("lost_sales_units_60d")))

    scored = (
        enr
        .join(stk, on=["store_id", "sku_id"], how="left")
        .fillna(0, subset=["stockout_events_60d", "lost_sales_units_60d"])
        # stockout risk: low days-of-supply + recent stockouts + positive trend
        .withColumn("stockout_risk_score",
            F.round(F.least(F.lit(1.0),
                F.when(F.col("days_of_supply") < 3, 0.6).otherwise(0.0) +
                F.least(F.col("stockout_events_60d") / 3.0, F.lit(0.3)) +
                F.when(F.col("velocity_trend") > 0.2, 0.2).otherwise(0.0)), 3))
        # confidence tier for quick UI grouping
        .withColumn("confidence_tier",
            F.when(F.col("confidence_score") >= 0.75, "HIGH")
             .when(F.col("confidence_score") >= 0.5, "MEDIUM").otherwise("LOW"))
        # plain-language explanation summary surfaced by the Canvas page
        .withColumn("explanation_summary",
            F.concat_ws(" ",
                F.concat(F.lit("Recommended"), F.lit(" "), F.col("recommended_qty").cast("string"),
                         F.lit(" units for"), F.lit(" "), F.col("sku_name"),
                         F.lit(" at"), F.lit(" "), F.col("store_name"), F.lit(".")),
                F.concat(F.lit("Forecast"), F.lit(" "), F.round("forecast_units", 0).cast("string"),
                         F.lit(" units over lead time vs"), F.lit(" "),
                         F.col("on_hand_units").cast("string"), F.lit(" on hand.")),
                F.when(F.col("low_confidence_flag"),
                       F.lit("Confidence is LOW — promo/event uplift or recent stockouts add uncertainty."))
                 .otherwise(F.lit("Confidence is supported by stable recent velocity.")),
                F.when(F.col("stockout_risk_score") > 0.5,
                       F.lit("Elevated stockout risk: low days-of-supply with recent out-of-stocks."))
                 .otherwise(F.lit("")) ))
        .withColumn("search_text",
            F.concat_ws(" ", F.col("sku_name"), F.col("department"), F.col("category"),
                        F.col("store_name"), F.col("region"), F.col("explanation_summary")))
    )
    return scored.select(
        "rec_id", "store_id", "store_name", "banner", "region", "district",
        "store_format", "pilot_flag", "sku_id", "sku_name", "department", "category",
        "brand", "perishability", "rec_date", "recommended_qty", "forecast_units",
        "on_hand_units", "on_order_units", "days_of_supply", "confidence_score",
        "confidence_tier", "low_confidence_flag", "forecast_variance",
        "avg_weekly_units_recent", "recent_sell_through", "velocity_trend",
        "stockout_events_60d", "lost_sales_units_60d", "stockout_risk_score",
        "retail_price", "case_pack", "shelf_capacity", "drivers_json",
        "explanation_summary", "search_text",
    )

# COMMAND ----------

@dlt.table(
    name="gold_recommendation_metrics",
    comment="Override/approval/confidence/variance/stockout metrics joined for Genie",
    table_properties={"quality": "gold"},
)
def gold_recommendation_metrics():
    feat = dlt.read("gold_recommendation_features")
    ov = dlt.read("silver_override_behavior")

    ov_agg = (
        ov.groupBy("rec_id").agg(
            F.first("override_qty").alias("override_qty"),
            F.first("delta_qty").alias("manager_adjustment_delta"),
            F.first("override_direction").alias("override_direction"),
            F.first("reason_code").alias("override_reason_code"),
            F.first("approval_status").alias("approval_status"),
            F.first("approval_latency_hours").alias("approval_latency_hours"),
            F.first("approved_despite_low_confidence").alias("approved_despite_low_confidence"),
        )
    )
    return (
        feat
        .join(ov_agg, on="rec_id", how="left")
        .withColumn("was_overridden", F.col("override_qty").isNotNull())
        .withColumn("manager_adjustment_delta", F.coalesce(F.col("manager_adjustment_delta"), F.lit(0)))
        .withColumn("final_status",
                    F.coalesce(F.col("approval_status"), F.lit("system_recommended")))
    )

# COMMAND ----------

@dlt.table(
    name="gold_store_category_summary",
    comment="Override rate, avg confidence, adjustment delta by store x department",
    table_properties={"quality": "gold"},
)
def gold_store_category_summary():
    m = dlt.read("gold_recommendation_metrics")
    return (
        m.groupBy("store_id", "store_name", "region", "department", "pilot_flag").agg(
            F.count("*").alias("total_recommendations"),
            F.sum(F.when(F.col("was_overridden"), 1).otherwise(0)).alias("override_count"),
            F.round(100.0 * F.sum(F.when(F.col("was_overridden"), 1).otherwise(0)) / F.count("*"), 2).alias("override_rate_pct"),
            F.round(F.avg("confidence_score"), 3).alias("avg_confidence"),
            F.round(F.avg("forecast_variance"), 3).alias("avg_forecast_variance"),
            F.round(F.avg("manager_adjustment_delta"), 2).alias("avg_adjustment_delta"),
            F.round(F.avg("stockout_risk_score"), 3).alias("avg_stockout_risk"),
            F.sum(F.when(F.col("approved_despite_low_confidence"), 1).otherwise(0)).alias("low_conf_approvals"),
        )
    )

# COMMAND ----------

@dlt.table(
    name="gold_tribal_knowledge",
    comment="Tribal-knowledge notes + override rationale unified for Vector Search",
    table_properties={"quality": "gold"},
)
def gold_tribal_knowledge():
    notes = dlt.read("bronze_tribal_knowledge_notes")
    stores = dlt.read("bronze_store_master")
    ov = dlt.read("silver_override_behavior")

    note_part = (
        notes
        .join(stores.select("store_id", "store_name", "region"), on="store_id", how="left")
        .select(
            F.col("note_id").alias("knowledge_id"),
            F.lit("note").alias("source_type"),
            "store_id", "store_name", "region", "department",
            F.col("sku_id"),
            F.col("note_text").alias("content"),
            F.col("author"),
            F.col("created_ts").cast("timestamp").alias("created_ts"),
        )
    )
    ov_part = (
        ov.filter(F.col("user_comment").isNotNull())
        .select(
            F.col("override_id").alias("knowledge_id"),
            F.lit("override_rationale").alias("source_type"),
            "store_id", "store_name", "region", "department",
            F.col("sku_id"),
            F.concat_ws(" | ", F.col("reason_code"), F.col("user_comment")).alias("content"),
            F.col("overridden_by").alias("author"),
            F.col("override_ts").cast("timestamp").alias("created_ts"),
        )
    )
    unified = note_part.unionByName(ov_part)
    return unified.withColumn(
        "search_text",
        F.concat_ws(" ", F.coalesce(F.col("department"), F.lit("")),
                    F.coalesce(F.col("store_name"), F.lit("")),
                    F.coalesce(F.col("region"), F.lit("")), F.col("content")))
