# 架构说明（ARCHITECTURE）

> 状态：**T8 定稿**（在 T0 初版基础上，按 G1 已交付的 T1–T6 实际实现汇总；T7 中文界面、T9 验收由各自任务交付，见第 8 节）。
> 配套：`ria/contracts.py`（冻结契约）、`docs/notes/T0.md`（签名与口径细则）、`docs/MODEL.md`（公式/规则）、
> `docs/FIXTURES.md`（数据来源）、`docs/SECURITY.md`（凭证与安全）。

## 1. 一句话

面向餐饮加盟商（尤其首次开店者）的**中文对话式选址投资测算 Agent**：
自然语言收集信息 → 解析候选点位 → 位置数据（云睿 MCP / mock 样例）→ 有来源标记的经营假设 →
确定性财务测算 → 多方案对比 / 版本保存回退 / 确认后应用 → 带来源与免责的中文报告。

## 2. 分层与依赖方向

```
            ┌──────────────────────────────────────────┐
            │  app.py + ria/ui（T7 中文界面，5 视图）    │  只做编排/展示，不写财务公式、不直接访问 SQLite、不发网络请求
            └───────────────────┬──────────────────────┘
        ┌──────────┬────────────┼────────────┬──────────────┐
        ▼          ▼            ▼            ▼              ▼
    ria.agent   ria.location   ria.revenue   ria.plans     ria.report
     (T4)         (T2)        ria.scenarios   (T5)          (T6)
        │          │            (T3)          │              │
        └──────────┴────────┬───────────────┴──────────────┘
                            ▼
                     ria.calc（T1）
                            ▼
                     ria.contracts（Lead 冻结，只读）
```

依赖规则（与 `docs/notes/T0.md` 一致，已在各模块实现中遵守）：
- `contracts ← 所有模块`；数据流方向 `location → revenue → calc → report`；
- `agent` 只依赖 `contracts`：不调用位置/计算/报告/存储，不做任何财务运算；
- `plans` 只做持久化、版本、对比、回退/应用审计，不重算财务数字（对比从版本快照读 `calc`）；
- `report` 只消费 `CalcResult / RevenueEstimate / PlanVersion / ComparisonResult`，不重算财务数字；
- `ui` 只调用服务层（`ria.agent / location / scenarios / revenue / calc / plans / report`），
  不直接访问 SQLite、不写公式、不发网络请求；
- 下层不得 import 上层；跨模块只通过 `ria/contracts.py` 的类型与 `docs/notes/T0.md` 冻结入口交互。

## 3. 数据流

```
用户台词 ──T4 规则抽取(可选LLM)──▶ ConversationState/Slot ──确认门禁──▶ confirmed_payload()
                                                                      │ profile / cost_params / sites / confirmations
地址/商圈/候选点 ──T2 resolve_sites──▶ SiteSpec ──fetch_snapshot──▶ SiteSnapshot（指数/画像/竞争/可达/来源/raw）
                                                                      │
             场景模板(T3 build_plan_draft) ──▶ PlanDraft.params(CostParams)
                                                                      ▼
                          estimate(snapshot, profile, params) ──▶ RevenueEstimate（区间+假设+来源+警告）
                                                                      │ to_financial_inputs()
                                                                      ▼
        apply_profile_rules(profile, params) ──▶ ProfileRuleOutcome（调整后 params + AppliedRule）
                                                                      │
        compute(outcome.params, profile, revenue_inputs=..., level="base") ──▶ CalcResult
                                                                      │
        evaluate_risks(profile, calc, revenue, snapshot, params) ──▶ list[RiskItem]
                                                                      │
        PlanService(plan_id).save_version(...) ──▶ PlanVersion（SQLite：plans / versions / confirmations）
                                                                      │
        compare(version_ids) ──▶ ComparisonResult（列=版本，行=指标+delta+highlights）
        rollback(plan, version) ──▶ 新 PlanVersion（parent_version_id 指向来源，不改写历史）
        confirm_version / apply_version ──▶ Confirmation 审计（action ∈ confirm/edit/reject/apply）
                                                                      │
        build_report(version, calc, revenue, comparisons) ──▶ ReportData（12 章节中文 Markdown + 来源附录）
                                                                      │
                                            T7 界面渲染 / Markdown 下载；scripts/demo.py 纯命令行复现
```

## 4. 模块职责与入口（与最终实现一致）

| 模块/文件 | 任务 | 职责 | 公开入口（实际实现） |
|---|---|---|---|
| `ria/contracts.py` | Lead | 跨模块数据类型、枚举常量、异常、序列化、`SiteSnapshot` 容错访问器 | 只读 import |
| `ria/calc/` | T1 | 确定性财务引擎：初始投入、月 P&L、折旧、爬坡、静态/累计回本、ROI、完整口径保本、三情景、自适应多因素敏感性/龙卷风、校验 | `ria.calc.compute`、`validate_params`、`param_warnings`、`validate_revenue_inputs`、`param_defaults`、`cost_item_spec/source`、`make_legacy_params` |
| `investment_calculator.py` | T1 | 旧 API 兼容壳（同名同返回键，委托新引擎） | `InvestmentParameters`、`calculate_*`、`validate_parameters`、`assess_budget` |
| `ria/location/` | T2 | 位置数据层：云睿 MCP JSON-RPC 客户端、mock/mcp 双 Provider、地址解析/围栏/代码字典、规范化、缓存与额度保护、只读探测与夹具 | `get_provider()`、`resolve_sites()`、`fetch_snapshot()`（3 组能力方法 `demographics_profile / traffic_daily / traffic_hourly / competition / reach`）、`invalidate_cache`、`cache_quota_status`、`resolve_codes`、校验函数 |
| `amap_service.py` | T2 | 高德 REST 兜底（地理编码 / 分页周边 POI / 分类统计） | `geocode_address`、`search_nearby_poi`、`poi_category_stats` 等（兼容旧函数名） |
| `ria/revenue/` | T3 | 位置指数→经营假设：综合指数、校准（参考店/显式锚点/未校准）、竞争/可达修正、客单价画像调整、来源与警告 | `ria.revenue.estimate()` |
| `ria/scenarios/` | T3 | 商场店/社区店模板与 `PlanDraft` 骨架 | `list_templates()`、`get_template()`、`build_plan_draft()` |
| `ria/agent/` | T4 | 中文槽位抽取（规则 + 可选 LLM 增强）、多轮追问、默认建议、确认/拒绝门禁 | `new_state`、`handle_message`、`next_question`、`confirm_fields`、`reject_fields`、`suggest_defaults` |
| `ria/plans/` | T5 | SQLite 方案库、版本号自增、确认审计、对比、回退（复制为新版本）、确认后应用 | `PlanService`：`create_plan / list_plans / get_plan / save_version / list_versions / get_version / confirm_version / compare / rollback / apply_version / list_confirmations` |
| `ria/report/` | T6 | 画像规则（`AppliedRule`）、风险规则库（`RiskItem`）、条件式建议、最坏现金需求、中文报告模板、措辞软化 | `apply_profile_rules()`、`evaluate_risks()`、`build_report()`、`to_markdown()`、`render_markdown()` |
| `app.py` + `ria/ui/` | T7 | 中文 5 视图：对话开户、点位与位置数据、测算与方案对比、报告、版本历史（开发中，见第 8 节） | `streamlit run app.py` |
| `scripts/demo.py` | T8 | 纯命令行离线全流程演示（对话→确认→位置→营收→规则→测算→风险→保存/对比/回退/应用→报告） | `python scripts/demo.py` |
| `scripts/record_fixtures.py` | T2 | 可选：用真实 MCP 取数写夹具（需 `RIA_REAL_MCP=1`，默认拒绝联网） | `python scripts/record_fixtures.py` |
| `scripts/smoke.sh` | T9 | 一键冒烟脚本（离线为主，真实 MCP 冒烟默认跳过） | `bash scripts/smoke.sh`（T9 交付） |
| `main.py` | T8 | 旧 CLI 基线示例（输出数值与改造前一致） | `python3 main.py` |

> 契约细节（字段/返回形状/序列化约定）见 `docs/notes/T0.md` 与 `ria/contracts.py`；
> 各模块最终 API 与口径详见 `docs/notes/T1.md … T6.md` 与 `docs/MODEL.md`。

## 5. 配置与配置化程度

| 配置/文件 | 内容 | 读取方 |
|---|---|---|
| `config/cost_defaults.yaml` | 41 个成本项默认值、参考区间/来源、默认折旧资产项 | `ria/calc/defaults.py`（PyYAML 惰性导入，缺失时内置兜底） |
| `config/scenarios.yaml` | 商场店/社区店模板（数值区间 + 结构段落，逐项带来源） | `ria/scenarios/templates.py` |
| `config/profile_rules.yaml` | 画像规则、风险阈值/严重级、结论建议参数 | `ria/report/config.py` / `rules.py` / `risks.py` |
| `config/location_codes.yaml` | 分类代码子集 + 中文别名 + 来源/验证标注 | `ria/location/codes.py` |
| `ria/location/tool_registry.json` | 24 个真实 MCP 工具 schema、9 项 MVP 能力映射、响应形态 | `ria/location/registry.py` |
| `ria/location/fixtures/*.json` | mock 示例点位（mall / community） | `ria/location/fixtures/__init__.py`、`MockLocationProvider` |
| `ria/revenue/benchmarks.py` | 品类基准区间、营收模型默认系数 | `ria/revenue/model.py` |

环境变量（全部可选；详见 `.env.example` 与 `docs/SECURITY.md`）：

| 变量 | 默认 | 作用 |
|---|---|---|
| `LOCATION_PROVIDER` | `mock` | `mock`（内置示例）/ `mcp`（真实云睿 MCP） |
| `RIA_LLM_PROVIDER` | `none` | `none`（规则抽取）/ `openai_compatible`（LLM 增强） |
| `AMAP_MCP_URL` / `AMAP_MCP_TOKEN` | 空 | 云睿 MCP 端点与 Bearer 令牌（仅真实模式） |
| `AMAP_API_KEY` | 空 | 高德 REST 地址解析 / 周边 POI 兜底 |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 空 | OpenAI-compatible 抽取增强 |
| `RIA_DATA_MONTH` | `202609` | 位置数据统计月份（YYYYMM） |
| `RIA_DB_PATH` | `data/ria.db` | 方案库 SQLite 路径 |
| `RIA_LOCATION_CACHE` / `RIA_LOCATION_CACHE_PATH` / `RIA_LOCATION_CACHE_TTL_HOURS` | `1` / `data/location_cache.json` / `720` | 位置缓存开关、路径、TTL（小时） |
| `RIA_LOCATION_MAX_CALLS` / `RIA_LOCATION_MAX_CREDITS` / `RIA_LOCATION_CREDIT_ESTIMATE` | `60` / `3000` / `2.5` | 真实调用次数 / 积分上限、单次积分估算 |
| `RIA_LOCATION_REACH_MODES` | `walk` | 可达圈查询模式（`walk,bike,drive` 会增加真实调用） |
| `RIA_REAL_MCP` | 未设置 | 仅 `mcp_probe` / `record_fixtures` 的手工真实取数开关（必须显式 `=1`） |

## 6. 离线优先与真实双模式

| 能力 | 默认（离线） | 真实模式 | 开关 |
|---|---|---|---|
| 位置数据 | `MockLocationProvider`：内置商场/社区示例点位，`is_mock=True`，不联网 | `McpLocationProvider`：云睿 MCP（stateless JSON-RPC over Streamable HTTP，`Authorization: Bearer`） | `LOCATION_PROVIDER=mock\|mcp` |
| 地址解析 / 候选点 | 「成都商场 / 成都社区」等关键词匹配内置候选点；无命中回落全部候选点 | MCP `amap_v3_place_text`；缺 MCP 时回落高德 REST 地理编码 | 同上 / `AMAP_API_KEY` |
| 自然语言抽取 | 确定性中文规则抽取器（`ria/agent/extract.py`） | OpenAI-compatible LLM 只输出槽位 JSON，白名单校验，失败自动回落规则 | `RIA_LLM_PROVIDER=none\|openai_compatible` |
| 报告 | 中文模板（`ria/report/builder.py`） | 同左（本版不接 LLM 润色；LLM 不得改数字） | — |
| 真实取数夹具 | 仓库内置 `fixtures/*.json`（mock） | `scripts/record_fixtures.py`（需 `RIA_REAL_MCP=1`，经缓存与额度保护） | `RIA_REAL_MCP=1`（手工脚本） |

- 所有 mock 数据带 `is_mock=True` 与 `SourceRef(kind="mcp", is_mock=True)`；
  `warnings` 固定含「指数不是人数、非实时」；界面顶部与报告固定显示「示例数据（mock）」或「实时 MCP · 统计月份」。
- 真实模式缺凭证、鉴权失败、网络异常都转成中文 `RiaUnavailableError`（不打印 token / 带凭证 URL，见 `ria/location/mcp_client.py::_redact`），
  且不会让离线演示失败。

## 7. 存储

- **方案库**：`PlanService` 使用 SQLite（默认 `RIA_DB_PATH=data/ria.db`），三张表：
  - `plans(plan_id PK, name, category, brand, notes, created_at, updated_at)`；
  - `versions(version_id PK, plan_id FK CASCADE, version_no, label, parent_version_id, status,
    profile_json, site_json, candidate_sites_json, snapshot_json, params_json, assumptions_json,
    revenue_json, calc_json, confirmations_json, created_at, applied_at, notes, extra_json,
    UNIQUE(plan_id, version_no))`；
  - `confirmations(id PK, version_id FK CASCADE, plan_id, field_id, action, timestamp, old_value_json,
    new_value_json, actor, note)`。
  - 每次操作独立连接/事务；写版本号/状态用 `BEGIN IMMEDIATE` 取写锁；JSON 列统一 `sort_keys=True` 紧凑 JSON。
  - 只追加审计；回退 = 复制旧版本内容生成新版本（`parent_version_id` 指向来源），不删除/不改写历史。
- **位置缓存**：`ria/location/cache.py::LocationStore` 单 JSON 文件（默认 `data/location_cache.json`），
  键 = `sha256(provider, tool, 规范化参数, month)`；内容含 `entries`（含 TTL）、`quota`（已用次数/积分/按工具）、`stats`；
  临时文件 + `os.replace` 原子写；缓存命中不消耗积分；mock 不计数。
- `data/` 已被 `.gitignore` 忽略；测试一律用 `tmp_path`（不写真实库）；演示脚本写 `data/demo_*.db` / `data/demo_report_*.md`。

## 8. 安全与口径底线

- `.env` 不入库（`.gitignore`）；`.env.example` 列全变量且不含真实值；日志/报告/异常不打印 token 或带凭证 URL
  （T2 `ria/location/mcp_client.py::_redact` 已实现，LLM 异常消息不含 Key/URL，T4 单测覆盖）。
- 每个输出数字/系数挂 `SourceRef`；指数 ≠ 人数、月均 ≠ 实时；mock 数据必须标注。
- AI 推断值未确认不得进入计算/报告（`Slot.status` + `confirm_fields` / `reject_fields` 门禁，`confirmed_payload()` 只含已确认）；
- LLM 不参与数值计算，确定性代码算钱；`app.py` / `ria/ui` 不写财务公式；
- 报告与界面固定免责声明「不构成投资建议」，禁用绝对化承诺词（T6 `FORBIDDEN_ABSOLUTE_WORDS` + `soften_absolute_wording`）。
- 真实 MCP 调用受缓存 + 额度保护（`RIA_LOCATION_MAX_CALLS` / `MAX_CREDITS`）与显式开关约束（`RIA_REAL_MCP=1`）；
  详细轮换与密钥扫描方法见 `docs/SECURITY.md`。

## 9. 交付状态与已知衔接点（供 T7 / T9 / Lead 参考）

- **已交付（G1 通过）**：T0 契约与基线、T1 – T6 六个模块（`pytest` 720 passed，覆盖率 87%）、`scripts/demo.py` 离线全流程。
- **并行中**：T7（`app.py`、`ria/ui/**`、`tests/ui/**`）正在重写中文 5 视图；当前仓库 `app.py` 可能仍是旧版单页计算器，
  以 T7 交付为准。T9 将补充 `tests/integration|e2e|acceptance` 与 `scripts/smoke.sh`、`docs/ACCEPTANCE.md`。
- **已知衔接缺陷（已登记 `docs/notes/T8.md`，未改业务代码）**：
  - **D3（T1/T3 接口衔接）**：`ria/calc/engine.py::compute` 在应用 `revenue_inputs` **之前**调用 `validate_params`，
    要求 `params.average_order_value > 0`；而 T3 `build_plan_draft().params` 的 `daily_customers / average_order_value`
    按设计为 0，直接 `compute(draft.params, revenue_inputs=est.to_financial_inputs())` 会抛
    「客单价必须大于 0」。`scripts/demo.py` 先用营收中值预填这两个字段后再传 `revenue_inputs` 作为兜底。
    建议 T1 在提供 `revenue_inputs` 且 `params.average_order_value == 0` 时跳过该条校验（或 T3/T7 显式预填）。
- **T0 观察项（非阻断）**：T2 夹具 `dining_consumption_level` 为价格段桶键，T3 客单价倾斜度回落到 `consumption_level`；
  默认未校准路径下 mall/community 日客流接近（约 96 vs 100 人/日），购买力差异主要体现在成本结构与参考店校准（见 `docs/DEMO.md`）。
