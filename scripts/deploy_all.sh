#!/usr/bin/env bash
# =============================================================================
# Store Order Recommendation System - Full Deployment
# =============================================================================
# End-to-end, idempotent deployment: SQL warehouse, Unity Catalog + volume,
# Lakebase instance + DB, synthetic data, Lakeflow pipeline, governance tags,
# serving tables, Vector Search, Genie Space, FM probe, Lakebase sync, App.
#
# Usage:
#   cp config.env.template config.env       # edit workspace details
#   databricks auth login --host $DATABRICKS_HOST --profile $DATABRICKS_PROFILE
#   source config.env
#   bash scripts/deploy_all.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="${SCRIPT_DIR}/.."
CONFIG="${ROOT_DIR}/config.env"
source "${CONFIG}" 2>/dev/null || true

: "${APP_NAME:=store-order-workbench}"
: "${SOR_CATALOG:=store_order_rec}"
: "${PIPELINE_NAME:=store-order-reco-pipeline}"
: "${PIPELINE_TARGET_SCHEMA:=gold}"
: "${VS_ENDPOINT_NAME:=store-order-reco-vs}"
: "${VS_INDEX_NAME:=${SOR_CATALOG}.gold.tribal_knowledge_vs_index}"
: "${SERVING_ENDPOINT:=databricks-claude-sonnet-4-5}"
: "${SOR_WAREHOUSE_NAME:=store-order-reco-warehouse}"
: "${LAKEBASE_INSTANCE:=store-order-reco-lakebase}"
: "${LAKEBASE_DATABASE:=store_order_rec}"
: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE in config.env}"
: "${DATABRICKS_USER:?Set DATABRICKS_USER in config.env}"
: "${DATABRICKS_HOST:?Set DATABRICKS_HOST in config.env}"

APP_WORKSPACE_PATH="${APP_WORKSPACE_PATH:-/Workspace/Users/${DATABRICKS_USER}/${APP_NAME}}"
P="--profile ${DATABRICKS_PROFILE}"
APP_DIR="${ROOT_DIR}/store-order-workbench-app"

BOLD=$'\033[1m'; RESET=$'\033[0m'; RED=$'\033[31m'; GREEN=$'\033[32m'; BLUE=$'\033[34m'
banner() { echo; echo "${BOLD}${BLUE}=== $* ===${RESET}"; }
abort()  { echo "${RED}ABORT:${RESET} $*" >&2; exit 1; }
ok()     { echo "${GREEN}OK:${RESET} $*"; }

persist_var() {
    local key="$1" val="$2"
    if grep -q "^export ${key}=" "${CONFIG}" 2>/dev/null; then
        python3 - "$key" "$val" "$CONFIG" <<'PY'
import re, sys
key, val, p = sys.argv[1], sys.argv[2], sys.argv[3]
src = open(p).read()
src = re.sub(rf'^export {key}=.*$', f'export {key}="{val}"', src, flags=re.M)
open(p, 'w').write(src)
PY
    else
        echo "export ${key}=\"${val}\"" >> "${CONFIG}"
    fi
}

warehouses_json() { databricks warehouses list ${P} -o json 2>/dev/null; }
find_warehouse_id_by_name() {
    warehouses_json | python3 -c "
import sys, json
d=json.load(sys.stdin); items=d.get('warehouses') if isinstance(d,dict) else d
for w in (items or []):
    if w.get('name')=='${1}': print(w.get('id','')); break
"
}
find_lakebase_instance() {
    databricks database list-database-instances ${P} -o json 2>/dev/null | python3 -c "
import sys, json
d=json.load(sys.stdin); items=d.get('database_instances') or d.get('instances') or [] if isinstance(d,dict) else d
for inst in (items or []):
    if inst.get('name')=='${1}': print(json.dumps(inst)); break
"
}

run_sql() {
    databricks api post /api/2.0/sql/statements ${P} --json "{
        \"warehouse_id\": \"${WH_ID}\",
        \"statement\": $(python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "$1"),
        \"wait_timeout\": \"30s\"
    }" | python3 -c "
import sys, json
d=json.load(sys.stdin); s=d.get('status',{}).get('state','?')
if s=='FAILED': print('FAILED:', d.get('status',{}).get('error',{}).get('message','?')); sys.exit(1)
print(f'OK ({s})')
"
}
run_sql_soft() {
    databricks api post /api/2.0/sql/statements ${P} --json "{
        \"warehouse_id\": \"${WH_ID}\",
        \"statement\": $(python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "$1"),
        \"wait_timeout\": \"30s\"
    }" > /dev/null 2>&1 || echo "  (soft) skipped: $1"
}

# =========================================================================== #
banner "Phase 1/11 - SQL Warehouse"
if [[ -n "${DATABRICKS_WAREHOUSE_ID:-}" ]]; then
    WH_ID="${DATABRICKS_WAREHOUSE_ID}"
    ok "Reusing warehouse ${WH_ID}"
else
    WH_ID="$(find_warehouse_id_by_name "${SOR_WAREHOUSE_NAME}")"
    if [[ -z "${WH_ID}" ]]; then
        databricks warehouses create --json "{
            \"name\": \"${SOR_WAREHOUSE_NAME}\", \"cluster_size\": \"2X-Small\",
            \"warehouse_type\": \"PRO\", \"enable_serverless_compute\": true,
            \"auto_stop_mins\": 10, \"max_num_clusters\": 1, \"min_num_clusters\": 1
        }" ${P} > /dev/null
        for i in $(seq 1 30); do
            WH_ID="$(find_warehouse_id_by_name "${SOR_WAREHOUSE_NAME}")"
            [[ -n "${WH_ID}" ]] && break; sleep 2
        done
    fi
    [[ -n "${WH_ID}" ]] || abort "Warehouse not available"
    ok "Warehouse id=${WH_ID}"
fi
persist_var "DATABRICKS_WAREHOUSE_ID" "${WH_ID}"
export DATABRICKS_WAREHOUSE_ID="${WH_ID}"

# =========================================================================== #
banner "Phase 2/11 - Unity Catalog"
run_sql "CREATE CATALOG IF NOT EXISTS ${SOR_CATALOG}"
for sch in bronze silver gold serving; do
    run_sql "CREATE SCHEMA IF NOT EXISTS ${SOR_CATALOG}.${sch}"
done
run_sql "CREATE VOLUME IF NOT EXISTS ${SOR_CATALOG}.bronze.source_files"
ok "Catalog ${SOR_CATALOG} + schemas + volume"

# =========================================================================== #
banner "Phase 3/11 - Lakebase instance"
if [[ -z "$(find_lakebase_instance "${LAKEBASE_INSTANCE}")" ]]; then
    databricks database create-database-instance --json "{
        \"name\": \"${LAKEBASE_INSTANCE}\", \"capacity\": \"CU_1\", \"node_count\": 1
    }" ${P} > /dev/null
    ok "Lakebase create submitted"
fi
for i in $(seq 1 60); do
    STATE=$(find_lakebase_instance "${LAKEBASE_INSTANCE}" | python3 -c "import sys,json; d=sys.stdin.read(); print(json.loads(d).get('state','') if d.strip() else '')" 2>/dev/null || echo "")
    [[ "${STATE}" == "AVAILABLE" ]] && break
    echo "  state=${STATE} (${i}/60)"; sleep 20
done
[[ "${STATE}" == "AVAILABLE" ]] || abort "Lakebase did not reach AVAILABLE (last=${STATE})"
PGHOST=$(find_lakebase_instance "${LAKEBASE_INSTANCE}" | python3 -c "import sys,json; print(json.load(sys.stdin).get('read_write_dns',''))")
persist_var "LAKEBASE_PGHOST" "${PGHOST}"
export LAKEBASE_PGHOST="${PGHOST}"
ok "Lakebase AVAILABLE @ ${PGHOST}"

databricks database create-database-catalog --json "{
    \"name\": \"${LAKEBASE_DATABASE}\", \"database_instance_name\": \"${LAKEBASE_INSTANCE}\",
    \"create_database_if_not_exists\": true
}" ${P} > /dev/null 2>&1 || true
TOKEN=$(databricks auth token ${P} -o json | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
uv run --with 'psycopg[binary]>=3.2' "${SCRIPT_DIR}/apply_lakebase_ddl.py" \
    --host "${PGHOST}" --database "${LAKEBASE_DATABASE}" --user "${DATABRICKS_USER}" \
    --token "${TOKEN}" --sql-file "${SCRIPT_DIR}/sql/store_order_rec_schema.sql"
ok "Lakebase schema applied"

# =========================================================================== #
banner "Phase 4/11 - Synthetic data"
(cd "${ROOT_DIR}" && SOR_CATALOG="${SOR_CATALOG}" uv run --with polars --with numpy \
    --with mimesis --with "databricks-connect>=16.4,<17.0" generate_data.py)
ok "Bronze data written"

# =========================================================================== #
banner "Phase 5/11 - Lakeflow pipeline"
NOTEBOOK_PATH="/Workspace/Users/${DATABRICKS_USER}/store-order-recommendation/pipeline_notebook"
databricks workspace mkdirs "/Workspace/Users/${DATABRICKS_USER}/store-order-recommendation" ${P} || true
databricks workspace import "${NOTEBOOK_PATH}" --file "${ROOT_DIR}/pipeline_notebook.py" \
    --format SOURCE --language PYTHON --overwrite ${P}
databricks api post /api/2.0/pipelines ${P} --json "{
    \"name\": \"${PIPELINE_NAME}\", \"catalog\": \"${SOR_CATALOG}\",
    \"target\": \"${PIPELINE_TARGET_SCHEMA}\", \"serverless\": true, \"continuous\": false,
    \"channel\": \"CURRENT\", \"libraries\": [{\"notebook\": {\"path\": \"${NOTEBOOK_PATH}\"}}],
    \"configuration\": {\"pipeline.volume_base\": \"/Volumes/${SOR_CATALOG}/bronze/source_files\"}
}" > /dev/null 2>&1 || echo "  (pipeline may already exist)"
PIPELINE_ID=$(databricks pipelines list ${P} -o json 2>/dev/null | \
    python3 -c "import sys,json; ps=json.load(sys.stdin); ps=ps if isinstance(ps,list) else ps.get('statuses',[]); print(next((p['pipeline_id'] for p in ps if p.get('name')=='${PIPELINE_NAME}'), ''))")
[[ -n "${PIPELINE_ID}" ]] || abort "Pipeline not found after create"
persist_var "PIPELINE_ID" "${PIPELINE_ID}"
databricks pipelines start-update "${PIPELINE_ID}" --full-refresh ${P} > /dev/null
echo "  Waiting for pipeline COMPLETED (up to 30 min)..."
for i in $(seq 1 90); do
    STATE=$(databricks pipelines get "${PIPELINE_ID}" ${P} -o json 2>/dev/null | \
        python3 -c "import sys,json; d=json.load(sys.stdin); lu=d.get('latest_updates',[]); print(lu[0].get('state','') if lu else d.get('state',''))" 2>/dev/null || echo "")
    [[ "${STATE}" == "COMPLETED" ]] && break
    [[ "${STATE}" == "FAILED" ]] && abort "Pipeline failed — check the UI"
    echo "  state=${STATE} (${i}/90)"; sleep 20
done
[[ "${STATE}" == "COMPLETED" ]] || abort "Pipeline did not complete (last=${STATE})"
ok "Pipeline COMPLETED (${PIPELINE_ID})"

# =========================================================================== #
banner "Phase 6/11 - Governance tags + serving tables"
bash "${SCRIPT_DIR}/04_setup_governance.sh" || true
(cd "${ROOT_DIR}" && SOR_CATALOG="${SOR_CATALOG}" uv run --with "databricks-connect>=16.4,<17.0" "${SCRIPT_DIR}/05_setup_serving.py")
ok "Governance + serving done"

# =========================================================================== #
banner "Phase 7/11 - Vector Search"
bash "${SCRIPT_DIR}/06_setup_vector_search.sh" || echo "  (VS setup soft-failed; continue)"

# =========================================================================== #
banner "Phase 8/11 - Genie Space"
GENIE_SPACE_ID=$(python3 "${SCRIPT_DIR}/07_setup_genie.py" 2>&1 | \
    grep -oE "Genie Space created: [a-zA-Z0-9-]+" | awk '{print $4}' | tail -1 || true)
if [[ -n "${GENIE_SPACE_ID}" ]]; then persist_var "GENIE_SPACE_ID" "${GENIE_SPACE_ID}"; ok "Genie ${GENIE_SPACE_ID}"
else echo "  Genie create returned no ID; create via UI if needed."; fi

# =========================================================================== #
banner "Phase 9/11 - Foundation Model probe"
PROBE=$(databricks api post "/serving-endpoints/${SERVING_ENDPOINT}/invocations" ${P} \
    --json '{"messages":[{"role":"user","content":"ping"}],"max_tokens":4}' 2>&1 | head -c 200)
if echo "${PROBE}" | grep -qi "content\|choices\|pong\|ping"; then ok "${SERVING_ENDPOINT} reachable"
else echo "  ${RED}WARN:${RESET} FM probe failed: ${PROBE}"; echo "  Set SERVING_ENDPOINT to a working endpoint (e.g. databricks-meta-llama-3-3-70b-instruct) and redeploy."; fi

# =========================================================================== #
banner "Phase 10/11 - Sync to Lakebase"
(cd "${ROOT_DIR}" && uv run --with "databricks-connect>=16.4,<17.0" --with 'psycopg[binary]>=3.2' \
    "${SCRIPT_DIR}/08_sync_lakebase.py")
ok "Lakebase synced"

# =========================================================================== #
banner "Phase 11/11 - Databricks App"
export GENIE_SPACE_ID="${GENIE_SPACE_ID:-}"
bash "${SCRIPT_DIR}/09_deploy_app.sh"

echo
echo "${BOLD}${GREEN}==================== DEPLOY COMPLETE ====================${RESET}"
echo "  Catalog:   ${SOR_CATALOG}"
echo "  Warehouse: ${WH_ID}"
echo "  Lakebase:  ${LAKEBASE_INSTANCE} / ${LAKEBASE_DATABASE}"
echo "  Pipeline:  ${PIPELINE_NAME} (${PIPELINE_ID})"
echo "  VS index:  ${VS_INDEX_NAME}"
echo "  Genie:     ${GENIE_SPACE_ID:-<unset>}"
echo "  App:       ${APP_NAME}"
