"""FastAPI 应用入口：REST API（/api/v1/*）+ 可选静态 SPA 托管（frontend/dist）。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ria.api.errors import register_exception_handlers
from ria.api.routers import calc, dialogue, location, meta, plans, reports

APP_VERSION = "0.2.0"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

app = FastAPI(
    title="餐饮开店选址与投资测算 Agent API",
    description="独立 Web 前端（React + Vite）与 Python REST API（FastAPI）",
    version=APP_VERSION,
)

# 开发期：Vite dev server（:5173）代理或直连；生产同源无需 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(meta.router)
api_router.include_router(dialogue.router)
api_router.include_router(location.router)
api_router.include_router(calc.router)
api_router.include_router(plans.router)
api_router.include_router(reports.router)
app.include_router(api_router)


def _dist_dir() -> Path:
    return FRONTEND_DIST


def _index_file() -> Path | None:
    index = _dist_dir() / "index.html"
    return index if index.is_file() else None


# 静态资源：若 dist/assets 存在则挂载（构建前不会注册，路由保持 404 JSON）
_assets_dir = _dist_dir() / "assets"
if _assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str) -> FileResponse:
    """SPA 静态托管与前端路由回退；未构建前端时给出清晰中文 JSON 提示。"""
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="接口或资源不存在")
    dist = _dist_dir()
    index = _index_file()
    if index is None:
        raise HTTPException(
            status_code=404,
            detail="前端尚未构建：请在 frontend/ 执行 npm ci && npm run build 后重启服务",
        )
    if full_path:
        candidate = (dist / full_path).resolve()
        try:
            candidate.relative_to(dist.resolve())
        except ValueError:
            candidate = index
        if candidate.is_file():
            return FileResponse(candidate)
    return FileResponse(index)


__all__ = ["app", "APP_VERSION", "FRONTEND_DIST"]
