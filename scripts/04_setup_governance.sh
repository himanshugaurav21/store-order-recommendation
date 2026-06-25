#!/usr/bin/env bash
# Phase 4: Governance - UC Tags for pilot prioritization (soft; failures ignored)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/../config.env" 2>/dev/null || true

: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE}"
: "${DATABRICKS_WAREHOUSE_ID:?Set DATABRICKS_WAREHOUSE_ID}"
: "${SOR_CATALOG:=store_order_rec}"

P="--profile ${DATABRICKS_PROFILE}"

echo "=== Phase 4: Governance / Tags ==="

run_sql_soft() {
    databricks api post /api/2.0/sql/statements ${P} --json "{
        \"warehouse_id\": \"${DATABRICKS_WAREHOUSE_ID}\",
        \"statement\": $(python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "$1"),
        \"wait_timeout\": \"30s\"
    }" > /dev/null 2>&1 && echo "  OK: $1" || echo "  (soft-skip) $1"
}

# Tag the catalog as a pilot rollout asset and mark high-impact categories /
# pilot segments for prioritization in Genie and the app.
run_sql_soft "ALTER CATALOG ${SOR_CATALOG} SET TAGS ('program' = 'store-order-reco', 'rollout' = 'pilot')"
run_sql_soft "ALTER TABLE ${SOR_CATALOG}.gold.gold_recommendation_features SET TAGS ('high_impact_categories' = 'Produce,Beverage,Dairy', 'segment' = 'pilot-stores')"
run_sql_soft "ALTER TABLE ${SOR_CATALOG}.gold.gold_recommendation_metrics SET TAGS ('certified' = 'true')"
run_sql_soft "ALTER TABLE ${SOR_CATALOG}.gold.gold_store_category_summary SET TAGS ('certified' = 'true')"

echo ""
echo "=== Phase 4 Complete ==="
