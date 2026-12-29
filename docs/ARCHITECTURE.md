# 架构说明（T0 初版，T8 定稿）

> 状态：T0 初版（Lead）。T8 在 Wave 2 汇总各模块最终实现后定稿。
> 配套：`ria/contracts.py`（冻结契约）、`docs/notes/T0.md`（签名与口径细则）。

## 1. 一句话

面向餐饮加盟商（尤其首次开店者）的**中文对话式选址投资测算 Agent**：自然语言收集信息 → 解析候选点位 → 位置数据（云睿 MCP / mock 样例）→ 有来源标记的经营假设 → 确定性财务测算 → 多方案对比 / 版本保存回退 / 中文报告。

## 2. 分层与依赖方向

```
            ┌─────────────────────────────┐
            │        app.py（T7 界面）     │  只做编排与展示，不写财务公式
            └──────────────┬──────────────┘
      ┌───────────┬────────┼─────────┬──────────────┐
      ▼           ▼        ▼         ▼              ▼
  ria.agent   ria.location ria.revenue  ria.plans  ria.report
   (T4)         (T2)        ria.scenarios  (T5)      (T6)
      │           │          (T3)          │            │
      └───────────┴──────┬─────────────────┴────────────┘
                         ▼
                  ria.calc（T1）
                         ▼
                  ria.contracts（Lead 冻结）
```

依赖规则：
- `contracts ← 所有模块`；`location → revenue → calc → report`；
- `agent` 只依赖 contracts，不直接算钱、不调位置/报告/存储；
- `plans` 只做持久化/对比/版本，算钱在 `calc`；
- `ui` 只调用服务层（`ria.calc/revenue/report/plans/location/agent`），不直接访问 SQLite、不写公式、不发网络请求；
- 下层不得 import 上层。

## 3. 数据流

```
用户台词 ──T4(规则/可选LLM)──▶ ConversationState/Slot ──确认门禁──▶ confirmed_payload
                                                               │
地址/商圈/候选点 ──T2──▶ SiteSpec ──▶ SiteSnapshot（指数/画像/竞争/可达/来源）
                                                               │
                          UserProfile + CostParams ──T3──▶ RevenueEstimate（区间+假设+来源）
                                                               │ to_financial_inputs()
                                                               ▼
                                    T1 compute(params, profile, revenue_inputs) ──▶ CalcResult
                                                               │
        T5 PlanService（SQLite plans/versions/confirmations）   │
                                                               ▼
                          T6 build_report(version, calc, revenue, comparisons) ──▶ ReportData
                                                               │
                                                               ▼
                                                T7 中文界面（5 视图）+ Markdown 下载
```

## 4. 模块职责

| 模块 | 任务 | 职责 | 入口 |
|---|---|---|---|
| `ria/contracts.py` | Lead | 跨模块数据类型、常量、异常、序列化、容错访问器 | 只读 import |
| `ria/location` | T2 | 云睿 MCP / 高德 REST 适配、候选点解析、围栏/代码字典、缓存与额度、mock 夹具 | `get_provider()` |
| `ria/revenue` | T3 | 指数→客流区间（参考店校准 / 品类基准×相对热度×竞争×可达）、客单价区间、来源与假设 | `estimate()` |
| `ria/scenarios` | T3 | 商场店/社区店场景模板与 `PlanDraft` 骨架 | `list_templates()/get_template()/build_plan_draft()` |
| `ria/calc` | T1 | 确定性财务引擎（初始投入、月 P&L、静态/累计回本、ROI、保本、三情景、自适应多因素敏感性/龙卷风、校验） | `compute()` |
| `ria/agent` | T4 | 中文槽位抽取（规则 + 可选 LLM）、追问、确认门禁 | `new_state()/handle_message()/confirm_fields()` |
| `ria/plans` | T5 | SQLite 方案库、版本递增、对比、回退（复制成新版本）、确认后应用与审计 | `PlanService` |
| `ria/report` | T6 | 画像规则（`AppliedRule`）、风险规则库（`RiskItem`）、条件式建议、中文报告模板 | `apply_profile_rules()/evaluate_risks()/build_report()` |
| `ria/ui` + `app.py` | T7 | 5 个视图：对话开户、点位与位置数据、测算与对比、报告、版本历史 | `streamlit run app.py` |
| 文档与演示 | T8 | README / MODEL / DEMO / TESTING / SECURITY / FIXTURES / scripts/demo.py | — |
| 验收 | T9 | 契约/集成/E2E/验收矩阵/密钥扫描 | `scripts/smoke.sh` |

## 5. 离线优先与双模式

| 能力 | 默认（离线） | 真实模式 | 开关 |
|---|---|---|---|
| 位置数据 | `MockLocationProvider`（内置商场/社区样例，`is_mock=True`） | `McpLocationProvider`（云睿 MCP） | `LOCATION_PROVIDER=mock|mcp` |
| 自然语言抽取 | 规则抽取器 | OpenAI-compatible LLM（只输出槽位 JSON，失败回落规则） | `RIA_LLM_PROVIDER=none|openai_compatible` |
| 地址解析 | 内置示例点 / 手工经纬度 | 高德 REST 地理编码 | `AMAP_API_KEY` |
| 报告 | 中文模板 | 可选 LLM 润色（不得改数字） | 同上 |

所有 mock 数据带 `is_mock=True` 与 `SourceRef(kind="mcp", is_mock=True)`；UI 顶部与报告必须显示「示例数据（mock）」或「实时 MCP · 统计月份」。

## 6. 存储

- `PlanService` 使用 SQLite（默认 `RIA_DB_PATH=data/ria.db`）：`plans` / `versions` / `confirmations` 三表；版本 JSON 字段保存完整契约快照（`to_dict()`）。
- `data/` 已在 `.gitignore`；测试一律用 `tmp_path`。
- 位置数据缓存（T2）：以 `(provider, tool, 规范化参数, month)` 为键，SQLite 或 JSON 文件，带 TTL 与调用计数。

## 7. 安全与口径底线

- `.env` 不入库；日志/报告/异常不打印 token；
- 每个数字带 `SourceRef`；指数 ≠ 人数，月均 ≠ 实时；
- AI 推断值未确认不得进入计算/报告（`Slot.status` + `confirm_fields`）；
- LLM 不参与数值计算；确定性代码算钱；
- 报告固定免责声明「不构成投资建议」，禁止「保证/稳赚/一定赚钱」表述。
