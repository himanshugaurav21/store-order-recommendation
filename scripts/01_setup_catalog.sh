#!/usr/bin/env bash
# Phase 1: Catalog, Schemas, Volume, Pilot Tags
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/../config.env" 2>/dev/null || true

: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE in config.env}"
: "${DATABRICKS_WAREHOUSE_ID:?Set DATABRICKS_WAREHOUSE_ID in config.env}"
: "${SOR_CATALOG:=store_order_rec}"

P="--profile ${DATABRICKS_PROFILE}"

echo "=== Phase 1: Catalog & Schema Setup ==="
echo "  Catalog: ${SOR_CATALOG}"

run_sql() {
    local sql="$1"
    echo "  SQL: ${sql}"
    databricks api post /api/2.0/sql/statements ${P} --json "{
        \"warehouse_id\": \"${DATABRICKS_WAREHOUSE_ID}\",
        \"statement\": $(python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "${sql}"),
        \"wait_timeout\": \"30s\"
    }" | python3 -c "
import sys, json
d = json.load(sys.stdin)
status = d.get('status', {}).get('state', 'UNKNOWN')
if status == 'FAILED':
    print('  FAILED:', d.get('status', {}).get('error', {}).get('message', 'Unknown'))
    sys.exit(1)
print(f'  OK ({status})')
"
}

run_sql "CREATE CATALOG IF NOT EXISTS ${SOR_CATALOG}"
for schema in bronze silver gold serving; do
    run_sql "CREATE SCHEMA IF NOT EXISTS ${SOR_CATALOG}.${schema}"
done
run_sql "CREATE VOLUME IF NOT EXISTS ${SOR_CATALOG}.bronze.source_files"

echo ""
echo "=== Phase 1 Complete ==="
