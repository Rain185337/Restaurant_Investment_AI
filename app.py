"""餐饮开店选址与投资测算 Agent — 单命令启动入口（FastAPI + 已构建的 React SPA）。

全部业务逻辑在 ``ria.*`` 服务层；本文件只负责检查前端构建产物并启动 Uvicorn。
启动：``uv run python app.py``（环境变量 ``RIA_HOST`` 默认 ``127.0.0.1``、``RIA_PORT`` 默认 ``8000``）。

开发期可改为热更新双终端：
- 后端：``uv run uvicorn ria.api.app:app --reload``
- 前端：``cd frontend && npm run dev``（Vite 代理 ``/api/*`` 到 FastAPI）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
FRONTEND_INDEX = PROJECT_ROOT / "frontend" / "dist" / "index.html"

BUILD_GUIDE = (
    "未找到前端构建产物：frontend/dist/index.html\n"
    "请先在项目根目录构建前端后再启动：\n"
    "  cd frontend && npm ci && npm run build\n"
    "然后重新运行：uv run python app.py"
)


def frontend_built() -> bool:
    """检查前端静态产物是否存在（FastAPI 直接托管 frontend/dist）。"""
    return FRONTEND_INDEX.is_file()


def main() -> int:
    if not frontend_built():
        print(BUILD_GUIDE, file=sys.stderr)
        return 1
    import uvicorn

    host = os.getenv("RIA_HOST", "127.0.0.1")
    port = int(os.getenv("RIA_PORT", "8000"))
    uvicorn.run("ria.api.app:app", host=host, port=port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
