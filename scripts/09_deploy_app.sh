#!/usr/bin/env bash
# Phase 9: Store Order Workbench App - build, sync, create (with resources), deploy
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="${SCRIPT_DIR}/.."
source "${ROOT_DIR}/config.env" 2>/dev/null || true

: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE}"
: "${DATABRICKS_USER:?Set DATABRICKS_USER}"
: "${DATABRICKS_WAREHOUSE_ID:?Set DATABRICKS_WAREHOUSE_ID}"
: "${SOR_CATALOG:=store_order_rec}"
: "${SERVING_ENDPOINT:=databricks-claude-sonnet-4-5}"
: "${APP_NAME:=store-order-workbench}"
: "${LAKEBASE_INSTANCE:=store-order-reco-lakebase}"
: "${LAKEBASE_DATABASE:=store_order_rec}"
: "${VS_INDEX_NAME:=${SOR_CATALOG}.gold.tribal_knowledge_vs_index}"
: "${GENIE_SPACE_ID:=}"
APP_WORKSPACE_PATH="${APP_WORKSPACE_PATH:-/Workspace/Users/${DATABRICKS_USER}/${APP_NAME}}"

P="--profile ${DATABRICKS_PROFILE}"
APP_DIR="${ROOT_DIR}/store-order-workbench-app"

echo "=== Phase 9: App Deployment ==="

echo "--- Preparing frontend ---"
# npm-free by default: ship the committed prebuilt bundle (dist.tgz). If you have
# node + deps installed and want a fresh build, it rebuilds; otherwise it uses the
# extracted prebuilt dist.
(
  cd "${APP_DIR}/frontend"
  if [ ! -f dist/index.html ] && [ -f dist.tgz ]; then
    echo "  extracting prebuilt dist.tgz"; tar -xzf dist.tgz
  fi
  if command -v npm >/dev/null 2>&1 && [ -d node_modules ]; then
    npm run build || echo "  WARN: build failed — using existing dist/"
  fi
  [ -f dist/index.html ] || { echo "  ERROR: no frontend dist available"; exit 1; }
)

echo "--- Generating app.yaml ---"
cat > "${APP_DIR}/app.yaml" <<YAML
command:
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
    value: "${SERVING_ENDPOINT}"
  - name: SOR_CATALOG
    value: "${SOR_CATALOG}"
  - name: DATABRICKS_WAREHOUSE_ID
    value: "${DATABRICKS_WAREHOUSE_ID}"
  - name: GENIE_SPACE_ID
    value: "${GENIE_SPACE_ID}"
  - name: VS_INDEX_NAME
    value: "${VS_INDEX_NAME}"
  - name: PGDATABASE
    value: "${LAKEBASE_DATABASE}"
YAML

echo "--- Syncing source to workspace ---"
(cd "${APP_DIR}" && databricks sync . "${APP_WORKSPACE_PATH}" \
    --exclude node_modules --exclude .venv --exclude __pycache__ --exclude .git \
    --exclude "frontend/src" --exclude "frontend/public" --exclude "frontend/node_modules" \
    --exclude ".databricks" --full ${P})

echo "--- Creating app (with Lakebase + warehouse resources) ---"
APP_JSON=$(cat <<EOF
{
    "name": "${APP_NAME}",
    "description": "Store Order Workbench - review, approve, override, explain, collaborate",
    "resources": [
        {
            "name": "sor_db",
            "database": {
                "database_name": "${LAKEBASE_DATABASE}",
                "instance_name": "${LAKEBASE_INSTANCE}",
                "permission": "CAN_CONNECT_AND_CREATE"
            }
        },
        {
            "name": "sor_warehouse",
            "sql_warehouse": {
                "id": "${DATABRICKS_WAREHOUSE_ID}",
                "permission": "CAN_USE"
            }
        },
        {
            "name": "sor_llm",
            "serving_endpoint": {
                "name": "${SERVING_ENDPOINT}",
                "permission": "CAN_QUERY"
            }
        }
    ]
}
EOF
)
databricks apps create "${APP_NAME}" --json "${APP_JSON}" ${P} > /dev/null 2>&1 || echo "  App may already exist"

# Grant the app service principal access to the catalog so its SQL succeeds.
APP_SP=$(databricks apps get "${APP_NAME}" ${P} -o json 2>/dev/null | \
    python3 -c "import sys,json; print(json.load(sys.stdin).get('service_principal_client_id',''))" 2>/dev/null || echo "")
if [[ -n "${APP_SP}" ]]; then
    run_sql_soft() {
        databricks api post /api/2.0/sql/statements ${P} --json "{
            \"warehouse_id\": \"${DATABRICKS_WAREHOUSE_ID}\",
            \"statement\": $(python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "$1"),
            \"wait_timeout\": \"30s\"
        }" > /dev/null 2>&1 || echo "  (soft) $1"
    }
    run_sql_soft "GRANT USE CATALOG ON CATALOG \`${SOR_CATALOG}\` TO \`${APP_SP}\`"
    for sch in bronze silver gold serving; do
        run_sql_soft "GRANT USE SCHEMA ON SCHEMA \`${SOR_CATALOG}\`.\`${sch}\` TO \`${APP_SP}\`"
        run_sql_soft "GRANT SELECT ON SCHEMA \`${SOR_CATALOG}\`.\`${sch}\` TO \`${APP_SP}\`"
    done
    run_sql_soft "GRANT MODIFY ON SCHEMA \`${SOR_CATALOG}\`.serving TO \`${APP_SP}\`"
fi

echo "--- Deploying ---"
databricks apps deploy "${APP_NAME}" --source-code-path "${APP_WORKSPACE_PATH}" ${P} > /dev/null
echo "  Waiting for app RUNNING..."
for i in $(seq 1 40); do
    STATE=$(databricks apps get "${APP_NAME}" ${P} -o json 2>/dev/null | \
        python3 -c "import sys,json; print(json.load(sys.stdin).get('app_status',{}).get('state',''))" 2>/dev/null || echo "")
    [[ "${STATE}" == "RUNNING" ]] && break
    echo "  state=${STATE} (${i}/40)"; sleep 15
done
APP_URL=$(databricks apps get "${APP_NAME}" ${P} -o json 2>/dev/null | \
    python3 -c "import sys,json; print(json.load(sys.stdin).get('url',''))" 2>/dev/null || echo "UNKNOWN")

echo ""
echo "=== Phase 9 Complete ==="
echo "  App URL: ${APP_URL}"
