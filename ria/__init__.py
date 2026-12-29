"""餐饮开店选址与投资测算 Agent 主包。

目录职责（详见 docs/ARCHITECTURE.md 与 docs/notes/T0.md）：
    ria.contracts   跨模块共享契约（Lead 独占，只读）
    ria.location    位置数据层（T2）
    ria.revenue     位置 → 经营假设（T3）
    ria.scenarios   商场店/社区店场景模板（T3）
    ria.calc        确定性计算引擎（T1）
    ria.agent       对话状态机与信息抽取（T4）
    ria.plans       方案库/版本/对比（T5）
    ria.report      报告/画像规则/风险（T6）
    ria.ui          Streamlit 界面（T7）
"""

__version__ = "0.2.0"
