"""ria.ui — Streamlit 中文界面（T7）。

- ``app.py`` 是唯一入口，内部只调用 ``ria.ui.main.run_app()``；
- 视图/流程只编排 ``ria.agent / ria.location / ria.revenue / ria.scenarios /
  ria.calc / ria.report / ria.plans`` 服务层，不写财务公式、不直接访问 SQLite、不发网络请求。
"""
from __future__ import annotations

from ria.ui.flows import VIEW_NAMES
from ria.ui.main import run_app

__all__ = ["run_app", "VIEW_NAMES"]
