"""ria.ui — 纯 Python 业务编排与中文展示辅助（Streamlit 界面已于 W3 退役）。

- ``flows``：可测试的业务编排（确认门禁、参数构建、营收/规则/测算、保存版本、对比），
  供 ``ria/api`` 路由、单测与 ``scripts/eval_strategy_benchmark.py`` 复用；
- ``display``：纯格式化 / 中文标签 / 口径文案；
- ``VIEW_NAMES``：旧视图名称元组，保留供 ``/api/v1/meta`` 与单测读取。

两模块都不依赖 Streamlit / Pandas / Plotly，不写财务公式、不直接访问 SQLite、不发网络请求。
"""
from __future__ import annotations

from ria.ui import display, flows
from ria.ui.flows import VIEW_NAMES

__all__ = ["VIEW_NAMES", "display", "flows"]
