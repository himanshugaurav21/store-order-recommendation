#!/usr/bin/env bash
# Phase 6: Vector Search over tribal knowledge + override rationale
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/../config.env" 2>/dev/null || true

: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE}"
: "${DATABRICKS_WAREHOUSE_ID:?Set DATABRICKS_WAREHOUSE_ID}"
: "${SOR_CATALOG:=store_order_rec}"
: "${VS_ENDPOINT_NAME:=store-order-reco-vs}"
: "${VS_INDEX_NAME:=${SOR_CATALOG}.gold.tribal_knowledge_vs_index}"
: "${VS_EMBEDDING_MODEL:=databricks-gte-large-en}"

P="--profile ${DATABRICKS_PROFILE}"

echo "=== Phase 6: Vector Search Setup ==="
echo "  Endpoint: ${VS_ENDPOINT_NAME}"
echo "  Index:    ${VS_INDEX_NAME}"

echo "--- Enabling Change Data Feed ---"
databricks api post /api/2.0/sql/statements ${P} --json "{
    \"warehouse_id\": \"${DATABRICKS_WAREHOUSE_ID}\",
    \"statement\": \"ALTER TABLE ${SOR_CATALOG}.gold.gold_tribal_knowledge SET TBLPROPERTIES (delta.enableChangeDataFeed = true)\",
    \"wait_timeout\": \"30s\"
}" > /dev/null 2>&1 || echo "  CDF may already be enabled"

echo "--- Creating Vector Search endpoint ---"
databricks api post /api/2.0/vector-search/endpoints ${P} --json "{
    \"name\": \"${VS_ENDPOINT_NAME}\", \"endpoint_type\": \"STANDARD\"
}" > /dev/null 2>&1 || echo "  Endpoint may already exist"

echo "  Waiting for endpoint ONLINE (up to 5 min)..."
for i in $(seq 1 30); do
    STATUS=$(databricks api get /api/2.0/vector-search/endpoints/${VS_ENDPOINT_NAME} ${P} 2>/dev/null | \
        python3 -c "import sys,json; print(json.load(sys.stdin).get('endpoint_status',{}).get('state',''))" 2>/dev/null || echo "PENDING")
    [ "$STATUS" = "ONLINE" ] && { echo "  ONLINE"; break; }
    echo "  status=${STATUS} (${i}/30)"; sleep 10
done

echo "--- Creating Vector Search index ---"
databricks api post /api/2.0/vector-search/indexes ${P} --json "{
    \"name\": \"${VS_INDEX_NAME}\",
    \"endpoint_name\": \"${VS_ENDPOINT_NAME}\",
    \"primary_key\": \"knowledge_id\",
    \"index_type\": \"DELTA_SYNC\",
    \"delta_sync_index_spec\": {
        \"source_table\": \"${SOR_CATALOG}.gold.gold_tribal_knowledge\",
        \"pipeline_type\": \"TRIGGERED\",
        \"embedding_source_columns\": [{
            \"name\": \"search_text\",
            \"model_endpoint_name\": \"${VS_EMBEDDING_MODEL}\"
        }],
        \"columns_to_sync\": [
            \"knowledge_id\", \"source_type\", \"store_id\", \"store_name\",
            \"region\", \"department\", \"sku_id\", \"content\", \"author\"
        ]
    }
}" > /dev/null 2>&1 && echo "  Index requested" || echo "  Index may already exist"

echo ""
echo "=== Phase 6 Complete (index syncs asynchronously) ==="
