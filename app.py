"""餐饮开店选址与投资测算 Agent — Streamlit 中文界面入口（T7）。

全部业务逻辑在 ``ria.*`` 服务层；本文件只做导航/编排/展示（见 ``ria/ui/main.py``）。
启动：``.venv/bin/python -m streamlit run app.py``
"""
from __future__ import annotations

from ria.ui.main import run_app

run_app()
