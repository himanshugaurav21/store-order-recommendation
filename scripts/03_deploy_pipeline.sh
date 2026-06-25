#!/usr/bin/env bash
# Phase 3: Lakeflow Declarative Pipeline Deployment
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="${SCRIPT_DIR}/.."
source "${ROOT_DIR}/config.env" 2>/dev/null || true

: "${DATABRICKS_PROFILE:?Set DATABRICKS_PROFILE}"
: "${DATABRICKS_USER:?Set DATABRICKS_USER}"
: "${SOR_CATALOG:=store_order_rec}"
: "${PIPELINE_NAME:=store-order-reco-pipeline}"
: "${PIPELINE_TARGET_SCHEMA:=gold}"

P="--profile ${DATABRICKS_PROFILE}"
NOTEBOOK_PATH="/Workspace/Users/${DATABRICKS_USER}/store-order-recommendation/pipeline_notebook"

echo "=== Phase 3: Pipeline Deployment ==="
echo "  Notebook: ${NOTEBOOK_PATH}"

databricks workspace mkdirs "/Workspace/Users/${DATABRICKS_USER}/store-order-recommendation" ${P} || true
databricks workspace import "${NOTEBOOK_PATH}" \
    --file "${ROOT_DIR}/pipeline_notebook.py" \
    --format SOURCE --language PYTHON --overwrite ${P}
echo "  Uploaded."

PIPELINE_JSON=$(cat <<EOF
{
    "name": "${PIPELINE_NAME}",
    "catalog": "${SOR_CATALOG}",
    "target": "${PIPELINE_TARGET_SCHEMA}",
    "serverless": true,
    "continuous": false,
    "channel": "CURRENT",
    "libraries": [{"notebook": {"path": "${NOTEBOOK_PATH}"}}],
    "configuration": {
        "pipelines.enableTrackHistory": "true",
        "pipeline.volume_base": "/Volumes/${SOR_CATALOG}/bronze/source_files"
    }
}
EOF
)

RESULT=$(databricks api post /api/2.0/pipelines ${P} --json "${PIPELINE_JSON}" 2>&1 || true)
PIPELINE_ID=$(echo "$RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin).get('pipeline_id',''))" 2>/dev/null || echo "")

if [ -z "$PIPELINE_ID" ]; then
    echo "  Pipeline may already exist. Looking it up..."
    PIPELINE_ID=$(databricks pipelines list ${P} -o json 2>/dev/null | \
        python3 -c "import sys,json; ps=json.load(sys.stdin); ps=ps if isinstance(ps,list) else ps.get('statuses',[]); print(next((p['pipeline_id'] for p in ps if p.get('name')=='${PIPELINE_NAME}'), ''))" 2>/dev/null || echo "")
fi

if [ -n "$PIPELINE_ID" ]; then
    echo "  Pipeline ID: ${PIPELINE_ID}"
    databricks pipelines start-update "${PIPELINE_ID}" --full-refresh ${P} || true
    echo "  Pipeline update triggered."
else
    echo "  ERROR: Could not create or find pipeline."
    exit 1
fi

echo ""
echo "=== Phase 3 Complete (Pipeline ID: ${PIPELINE_ID:-UNKNOWN}) ==="
