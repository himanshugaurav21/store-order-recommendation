"""Store Order Workbench — FastAPI entry point.

Operational surface for store-side users to review, approve, override, explain,
and collaborate on store order recommendations. Hot state lives in Lakebase;
analytics + explainability come from Unity Catalog gold/serving via a warehouse.
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from server.routes import dashboard, recommendations, discussions, agent_route

app = FastAPI(title="Store Order Workbench")

app.include_router(dashboard.router)
app.include_router(recommendations.router)
app.include_router(discussions.router)
app.include_router(agent_route.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "store-order-workbench"}


FRONTEND_DIR = Path(__file__).parent / "frontend" / "dist"
if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIR / full_path
        if candidate.exists() and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIR / "index.html")
