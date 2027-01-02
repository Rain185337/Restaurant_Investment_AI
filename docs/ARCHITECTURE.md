# 架构说明（ARCHITECTURE）

> 状态：**P2 定稿**（在 T0 初版、W3 定稿、P0/P1 决策链路升级基础上，按 P2 多点位排序/合同生命周期/投后实绩闭环交付后的最终实现更新）。
> 配套：`ria/contracts.py`（冻结契约）、`docs/notes/T0.md`（签名与口径细则）、`docs/MODEL.md`（公式/规则）、
> `docs/FIXTURES.md`（数据来源）、`docs/SECURITY.md`（凭证与安全）、`docs/ACCEPTANCE.md`（23 项验收与证据）。

## 1. 一句话

面向餐饮加盟商（尤其首次开店者）的**中文对话式选址投资测算 Agent**：
自然语言收集信息 → 解析候选点位 → 位置数据（云睿 MCP / mock 样例）→ 有来源标记的经营假设 →
确定性财务测算 → 多方案对比 / 版本保存回退 / 确认后应用 → 带来源与免责的中文报告（Streamlit 中文 5 视图 + 纯命令行演示）。

## 2. 分层与依赖方向

```
            ┌────────────────────────────────────────────────────┐
            │  app.py → ria/ui/（T7 中文 5 视图，11 个模块）        │  只做编排/展示，不写财务公式、不直接访问 SQLite、不发网络请求
            └───────────────────────┬────────────────────────────┘
        ┌──────────┬───────────────┼────────────┬──────────────┐
        ▼          ▼               ▼            ▼              ▼
    ria.agent   ria.location    ria.revenue   ria.plans     ria.report
     (T4)         (T2)         ria.scenarios   (T5)          (T6)
        │          │             (T3)          │              │
        └──────────┴────────┬─────────────────┴──────────────┘
                            ▼
                     ria.calc（T1）
                            ▼
                     ria.contracts（Lead 冻结，只读）
```

依赖规则（与 `docs/notes/T0.md` 一致，已在各模块实现与 T7 界面中遵守）：
- `contracts ← 所有模块`；数据流方向 `location → revenue → calc → report`；
- `agent` 只依赖 `contracts`：不调用位置/计算/报告/存储，不做任何财务运算；
- `plans` 只做持久化、版本、对比、回退/应用审计，不重算财务数字（对比从版本快照读 `calc`）；
- `report` 只消费 `CalcResult / RevenueEstimate / PlanVersion / ComparisonResult`，不重算财务数字；
- `ui` 只调用服务层（`ria.agent / location / scenarios / revenue / calc / plans / report`）：
  无 SQLite 直连、无 `requests/urllib`、无财务公式（`grep -rnE "sqlite3|requests|urllib|urlopen|http://|https://" ria/ui app.py` 无命中；T7 单测与静态检查已验证）；
- 下层不得 import 上层；跨模块只通过 `ria/contracts.py` 的类型与 `docs/notes/T0.md` 冻结入口交互。

## 3. 数据流

```
用户台词 ──T4 规则抽取(可选LLM)──▶ ConversationState/Slot ──确认门禁──▶ confirmed_payload()
                                                                      │ profile / cost_params / sites / confirmations
地址/商圈/候选点 ──T2 resolve_sites──▶ SiteSpec ──fetch_snapshot──▶ SiteSnapshot（指数/画像/竞争/可达/来源/raw）
                                                                      │
             场景模板(T3 build_plan_draft) ──▶ PlanDraft.params(CostParams)
               （界面默认 daily_customers / average_order_value = 0，extras.defaults_used = True）
                                                                      ▼
                          estimate(snapshot, profile, params) ──▶ RevenueEstimate（区间+假设+来源+警告）
                                                                      │ to_financial_inputs()
                                                                      ▼
        apply_profile_rules(profile, params) ──▶ ProfileRuleOutcome（计算用；调整后 params + AppliedRule）
        apply_profile_rules(profile, params, calc=calc) ──▶ 展示/记录用（含 budget_over，与报告一致）
                                                                      │
        compute(outcome.params, profile, revenue_inputs=..., level="base") ──▶ CalcResult
               （有效 revenue_inputs 时允许 params.average_order_value == 0：D3 已修复）
                                                                      │
        evaluate_risks(profile, calc, revenue, snapshot, params, monte_carlo=…, lifecycle=…) ──▶ list[RiskItem]（P1 26 类 → P2 30 类风险码）
                                                                      │
        PlanService(plan_id).save_version(...) ──▶ PlanVersion（SQLite：plans / versions / confirmations / store_actuals）
        [P2] simulate_lifecycle_cashflow(calc, params) ──▶ 租约/加盟合同 NPV/IRR/覆盖比 + 4 类合同风险码
        [P2] flows.screen_sites([(snapshot, params), ...]) ──▶ estimate_batch → ... → rank_candidates（门禁优先排序 + 帕累托前沿）
        [P2] PlanService.store_actuals + calibration_feedback ──▶ 四维偏差归因 → 经验贝叶斯 → 实绩转 ReferenceStore
                                                                      │
        compare(version_ids) ──▶ ComparisonResult（列=版本，行=指标+delta+highlights）
        rollback(plan, version) ──▶ 新 PlanVersion（parent_version_id 指向来源，不改写历史）
        confirm_version / apply_version ──▶ Confirmation 审计（action ∈ confirm/edit/reject/apply）
                                                                      │
        build_report(version, calc, revenue, comparisons) ──▶ ReportData（12 章节中文 Markdown + 来源附录）
                                                                      │
                         app.py / ria/ui 中文 5 视图渲染与 Markdown 下载；scripts/demo.py 纯命令行复现
```

## 4. 模块职责与入口（与最终实现一致）

| 模块/文件 | 任务 | 职责 | 公开入口（实际实现） |
|---|---|---|---|
| `ria/contracts.py` | Lead | 跨模块数据类型、枚举常量、异常、序列化、`SiteSnapshot` 容错访问器 | 只读 import |
| `ria/calc/` | T1 | 确定性财务引擎：初始投入、月 P&L、折旧、爬坡、静态/累计回本、ROI、完整口径保本、三情景、自适应多因素敏感性/龙卷风、校验、双渠道成本联动（佣金仅外卖/包材按单）、淡旺季+爬坡逐月现金流时间轴（`ria/calc/cashflow.py`）、纯标准库确定性蒙特卡洛（`ria/calc/montecarlo.py`）、**P2-2 租约与加盟合同生命周期**（`ria/calc/lifecycle.py`：装修期/免租期/年递增/抽成取高/续约/翻新/押金退还 → 租期覆盖比/NPV/IRR/峰值资金需求）；`defaults_used` 参数来源标注 | `compute`、`validate_params`、`revenue_inputs_order_value_is_valid`、`param_warnings`、`validate_revenue_inputs`、`param_defaults`、`cost_item_spec/source`、`make_legacy_params`、`simulate_cashflow_timeline`、`run_monte_carlo`、`simulate_lifecycle_cashflow`、`normalize_lease_contract`、`normalize_franchise_contract` |
| `investment_calculator.py` | T1 | 旧 API 兼容壳（同名同返回键，委托新引擎） | `InvestmentParameters`、`calculate_*`、`validate_parameters`、`assess_budget` |
| `ria/location/` | T2 | 位置数据层：云睿 MCP JSON-RPC 客户端、mock/mcp 双 Provider、地址解析/围栏/代码字典、规范化、缓存与额度保护、只读探测与夹具、`RIA_REAL_MCP=0` 硬关闭 | `get_provider()`、`resolve_sites()`、`fetch_snapshot()`（能力方法 `demographics_profile / traffic_daily / traffic_hourly / competition / reach`）、`invalidate_cache`、`cache_quota_status`、`resolve_codes`、校验函数 |
| `amap_service.py` | T2 | 高德 REST 兜底（地理编码 / 分页周边 POI / 分类统计） | `geocode_address`、`search_nearby_poi`、`poi_category_stats` 等（兼容旧函数名） |
| `ria/revenue/` | T3 | 位置指数→经营假设：综合指数、六级校准（参考店 / field_audit 实地踩点 / 显式锚点 / peer_relative / district_relative / 未校准）、面积密度归一化、供需分母竞争与同品牌蚕食、价格区间桶客单价画像、客群匹配/时段对齐诊断、双渠道（堂食+外卖）拆分与产能上限诊断、来源与警告；**P2-3 投后实绩四维偏差归因 / 经验贝叶斯收缩 / 实绩转参考店**（`ria/revenue/calibration_feedback.py`） | `ria.revenue.estimate()`、`ria.revenue.estimate_batch()`、`ria/revenue/fit.py`、`ria/revenue/channels.py`（`evaluate_channels`、`evaluate_capacity`、`compute_bike_reach_factor`）、`ria/revenue/field_audit.py`（`evaluate_field_audit`、`evaluate_property_checks`、`evaluate_micro_exposure`）、`ria/revenue/calibration_feedback.py`（`attribute_profit_variance`、`compute_empirical_calibration`、`actual_to_reference_store`） |
| `ria/scenarios/` | T3 | 商场店/社区店模板与 `PlanDraft` 骨架 | `list_templates()`、`get_template()`、`build_plan_draft()` |
| `ria/agent/` | T4 | 中文槽位抽取（规则 + 可选 LLM 增强）、多轮追问、默认建议、确认/拒绝门禁 | `new_state`、`handle_message`、`next_question`、`confirm_fields`、`reject_fields`、`suggest_defaults` |
| `ria/plans/` | T5 | SQLite 方案库、版本号自增、确认审计、对比、回退（复制为新版本）、确认后应用；**P2-3 `store_actuals` 投后实绩表**（仅存储/校验/存取，不 import revenue/report/calc） | `PlanService`：`create_plan / list_plans / get_plan / save_version / list_versions / get_version / confirm_version / compare / rollback / apply_version / list_confirmations / record_actual / list_actuals / delete_actual` |
| `ria/report/` | T6 | 画像规则（`AppliedRule`）、风险规则库（`RiskItem`，P1 26 类 → P2 后 30 类含 `COST_DEFAULTS_USED` 与 P0/P1/P2 新增 14 类）、三层决策门禁（`classify_risk_tiers`）、逆向保本/现金存活月数/招商话术核验（`reverse_stress.py`）、**P2-1 多候选点位四维加权排序与帕累托前沿**（`ranking.py`：`score_candidate / rank_candidates`）、条件式建议、最坏现金需求、中文报告模板（P2-2 生命周期表/P2-1 排序表/P2-3 投后复盘表）、措辞软化（含对比表，D6 修复）、标题回退（品牌占位 → 品类，D5 修复）、`defaults_used` 参数来源声明 | `apply_profile_rules()`、`evaluate_risks()`、`classify_risk_tiers()`、`defaults_used_flag()`、`evaluate_reverse_stress()`、`evaluate_franchise_claim()`、`score_candidate()`、`rank_candidates()`、`build_report()`、`to_markdown()`、`render_markdown()` |
| `app.py` + `ria/api/` + `frontend/` | F0–F11 | 独立 Web 前端（React 19 + TypeScript 5 + Vite 6，`frontend/src/`：5 视图 / 11 个纯 SVG 中文动效图表 / Design Tokens）与 FastAPI + Uvicorn REST API（`ria/api/`：app / schemas / errors / session_store / routers/*）；`app.py` 单命令启动并托管 `frontend/dist`；纯 Python 编排保留 `ria/ui/flows.py` 与 `ria/ui/display.py` | `uv run python app.py`（FastAPI `StaticFiles` + SPA fallback）；开发期 Vite `npm run dev` 代理 `/api`；Playwright E2E + Vitest |
| `scripts/demo.py` | T8 | 纯命令行离线全流程演示（12 步：对话→确认→位置→营收→规则→测算→风险→P0/P1→保存/对比/回退/应用→报告）；与界面同一口径；P0/P1 展示多点位对比、位置特征、三层门禁/逆向/招商核验、双渠道/淡旺季/蒙特卡洛/实地踩点；**P2 展示多候选点位排序与帕累托、36 个月租约生命周期 NPV/IRR/合同风险、投后实绩四维归因/贝叶斯/参考店反哺** | `python scripts/demo.py [--db/--report/--no-report/--month]` |
| `scripts/record_fixtures.py` | T2 | 可选：用真实 MCP 取数写夹具（需 `RIA_REAL_MCP=1`，默认拒绝联网） | `python scripts/record_fixtures.py` |
| `scripts/smoke.sh` | T9/F11 | 一键离线冒烟（6 步：环境 → 全量 pytest → `main.py` 基线 → `demo.py --no-report` → 前端构建 + FastAPI/SPA `/api/v1/health` 与 `/` 探测 + Playwright 无头冒烟 → 密钥扫描；中文分节 + PASS/FAIL 汇总） | `bash scripts/smoke.sh` |
| `main.py` | T8 | 旧 CLI 基线示例（输出数值与改造前一致） | `python3 main.py` |

> 契约细节（字段/返回形状/序列化约定）见 `docs/notes/T0.md` 与 `ria/contracts.py`；
> 各模块最终 API 与口径详见 `docs/notes/T1.md … T7.md` 与 `docs/MODEL.md`。

## 5. 配置与配置化程度

| 配置/文件 | 内容 | 读取方 |
|---|---|---|
| `config/cost_defaults.yaml` | 41 个成本项默认值、参考区间/来源、默认折旧资产项 | `ria/calc/defaults.py`（PyYAML 惰性导入，缺失时内置兜底） |
| `config/scenarios.yaml` | 商场店/社区店模板（数值区间 + 结构段落，逐项带来源） | `ria/scenarios/templates.py` |
| `config/profile_rules.yaml` | 画像规则、风险阈值/严重级（P1 26 类 → P2 30 类）、三层门禁映射（`risk_tiers`）、逆向压力参数（`reverse_stress`）、招商核验比例（`franchise_claim`）、P1 产能/季节/蒙特卡洛阈值与分布（`monte_carlo`）、P2-1 多点位排序权重与评分映射（`site_ranking`）、结论建议参数（含 `advice.defaults_used` 声明文案） | `ria/report/config.py` / `rules.py` / `risks.py` / `reverse_stress.py` / `ranking.py` / `builder.py` / `ria/calc/montecarlo.py` |
| `config/category_profiles.yaml` | P0-2 品类客群画像与主营时段 + P1-1 渠道默认（`channel_defaults`）/产能（`capacity`）/12 月季节系数（`seasonality_curve`，均值=1.0）（7 个品类） | `ria/revenue/fit.py`、`ria/revenue/channels.py` |
| `config/field_audit_rules.yaml` | P1-3 实地踩点规则：物业必检/一票否决、微观曝光评分权重与映射、品类客流漏斗率、竞品折算系数 | `ria/revenue/field_audit.py` |
| `config/contract_rules.yaml` | P2-2 合同生命周期默认参数与风险阈值（`defaults / ui_defaults / lease_risks / franchise_risks`）+ P2-3 经验贝叶斯参数（`calibration_feedback`：k=6、夹紧 [0.60,1.50]、样本门槛 3、窗口 3 个月） | `ria/calc/lifecycle.py`、`ria/report/risks.py`、`ria/revenue/calibration_feedback.py` |
| `config/location_codes.yaml` | 分类代码子集 + 中文别名 + 来源/验证标注 | `ria/location/codes.py` |
| `ria/location/tool_registry.json` | 24 个真实 MCP 工具 schema、9 项 MVP 能力映射、响应形态 | `ria/location/registry.py` |
| `ria/location/fixtures/*.json` | mock 示例点位（mall / community） | `ria/location/fixtures/__init__.py`、`MockLocationProvider` |
| `ria/revenue/benchmarks.py` | 品类基准区间、营收模型默认系数（含 P0：`peer_*` / `district_*` / `audience_*` / `time_slot_*` / `price_tier_*` / `competition_demand_*` / `agglomeration_*` / `self_cannibalization_*`） | `ria/revenue/model.py`、`ria/revenue/fit.py` |

环境变量（全部可选，共 18 个；详见 `.env.example` 与 `docs/SECURITY.md`）：

| 变量 | 默认 | 作用 |
|---|---|---|
| `LOCATION_PROVIDER` | `mock` | `mock`（内置示例）/ `mcp`（真实云睿 MCP） |
| `RIA_LLM_PROVIDER` | `none` | `none`（规则抽取）/ `openai_compatible`（LLM 增强） |
| `AMAP_MCP_URL` / `AMAP_MCP_TOKEN` | 空 | 云睿 MCP 端点与 Bearer 令牌（仅真实模式） |
| `AMAP_API_KEY` | 空 | 高德 REST 地址解析 / 周边 POI 兜底 |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 空 | OpenAI-compatible 抽取增强 |
| `RIA_DATA_MONTH` | `202609` | 位置数据统计月份（YYYYMM） |
| `RIA_LOCATION_DISTRICT_BASELINE` | 未设置（关闭） | 设为 `1` 时 `fetch_snapshot` 附带同行政区月级客流基准（`district_relative` 半校准；mock 为示例基准，真实 MCP 多 1 次行政区调用/积分） |
| `RIA_DB_PATH` | `data/ria.db` | 方案库 SQLite 路径 |
| `RIA_LOCATION_CACHE` | `1` | `0` 关闭位置缓存包装 |
| `RIA_LOCATION_CACHE_PATH` | `data/location_cache.json` | 位置缓存 JSON 路径（测试经 `tests/conftest.py` 指向临时目录） |
| `RIA_LOCATION_CACHE_TTL_HOURS` | `720` | 缓存有效期（小时） |
| `RIA_LOCATION_MAX_CALLS` | `60` | 单次运行最大真实调用次数 |
| `RIA_LOCATION_MAX_CREDITS` | `3000` | 最大积分额度 |
| `RIA_LOCATION_CREDIT_ESTIMATE` | `2.5` | 返回无 `chargeCnt` 时的单次积分估算 |
| `RIA_LOCATION_REACH_MODES` | `walk` | 可达圈查询模式（`walk,bike,drive` 会增加真实调用） |
| `RIA_REAL_MCP` | 未设置（空） | 真实 MCP 联网开关（仅进程环境变量，不从 `.env` 自动加载）：`0` → 硬关闭真实调用（中文报错提示切回 mock）；`1` → 允许真实调用（也是 `mcp_probe` / `record_fixtures` 门禁与 pytest 内真实冒烟开关）；未设置时真实模式按凭证调用（pytest 默认禁止真实联网） |

## 6. 离线优先与真实双模式

| 能力 | 默认（离线） | 真实模式 | 开关 |
|---|---|---|---|
| 位置数据 | `MockLocationProvider`：内置商场/社区示例点位，`is_mock=True`，不联网 | `McpLocationProvider`：云睿 MCP（stateless JSON-RPC over Streamable HTTP，`Authorization: Bearer`） | `LOCATION_PROVIDER=mock\|mcp`（`RIA_REAL_MCP=0` 可硬关闭） |
| 地址解析 / 候选点 | 「成都商场 / 成都社区」等关键词匹配内置候选点；无命中回落全部候选点 | MCP `amap_v3_place_text`；缺 MCP 时回落高德 REST 地理编码 | 同上 / `AMAP_API_KEY` |
| 自然语言抽取 | 确定性中文规则抽取器（`ria/agent/extract.py`） | OpenAI-compatible LLM 只输出槽位 JSON，白名单校验，失败自动回落规则 | `RIA_LLM_PROVIDER=none\|openai_compatible` |
| 报告 | 中文模板（`ria/report/builder.py`） | 同左（本版不接 LLM 润色；LLM 不得改数字） | — |
| 真实取数夹具 | 仓库内置 `fixtures/*.json`（mock） | `scripts/record_fixtures.py`（需 `RIA_REAL_MCP=1`，经缓存与额度保护） | `RIA_REAL_MCP=1`（手工脚本） |

- 所有 mock 数据带 `is_mock=True` 与 `SourceRef(kind="mcp", is_mock=True)`；
  `warnings` 固定含「指数不是人数、非实时」；界面顶部/侧边栏与报告固定显示「示例数据（mock）」或「实时 MCP · 统计月份」。
- 真实模式缺凭证、鉴权失败、网络异常、`RIA_REAL_MCP=0` 硬关闭都转成中文 `RiaUnavailableError`
  （不打印 token / 带凭证 URL，见 `ria/location/mcp_client.py::_redact`），且不会让离线演示失败。
- 测试环境（pytest）默认禁止真实 MCP：除非显式 `RIA_REAL_MCP=1` 或注入离线 transport。

## 7. 存储

- **方案库**：`PlanService` 使用 SQLite（默认 `RIA_DB_PATH=data/ria.db`），四张表（P2-3 新增 `store_actuals`）：
  - `plans(plan_id PK, name, category, brand, notes, created_at, updated_at)`；
  - `versions(version_id PK, plan_id FK CASCADE, version_no, label, parent_version_id, status,
    profile_json, site_json, candidate_sites_json, snapshot_json, params_json, assumptions_json,
    revenue_json, calc_json, confirmations_json, created_at, applied_at, notes, extra_json,
    UNIQUE(plan_id, version_no))`；
  - `confirmations(id PK, version_id FK CASCADE, plan_id, field_id, action, timestamp, old_value_json,
    new_value_json, actor, note)`；
  - `store_actuals(actual_id PK, plan_id FK CASCADE, version_id FK CASCADE, month, operating_days,
    actual_daily_customers, actual_aov, actual_monthly_revenue, actual_delivery_share, actual_material_cost,
    actual_fixed_cost, actual_monthly_total_cost, actual_monthly_net_profit, notes, created_at, extra_json,
    UNIQUE(version_id, month))`（P2-3 投后实绩；同版本同月默认拒绝重复录入，`replace=True` 受控更新；随计划/版本级联删除）。
  - 每次操作独立连接/事务；写版本号/状态用 `BEGIN IMMEDIATE` 取写锁；JSON 列统一 `sort_keys=True` 紧凑 JSON。
  - 只追加审计；回退 = 复制旧版本内容生成新版本（`parent_version_id` 指向来源），不删除/不改写历史。
  - 参数来源标记随版本保存：`params.extras["defaults_used"]` 落库，界面同时镜像到 `version.extra["defaults_used"]`。
- **位置缓存**：`ria/location/cache.py::LocationStore` 单 JSON 文件（默认 `data/location_cache.json`，可由 `RIA_LOCATION_CACHE_PATH` 改），
  键 = `sha256(provider, tool, 规范化参数, month)`；内容含 `entries`（含 TTL）、`quota`（已用次数/积分/按工具）、`stats`；
  临时文件 + `os.replace` 原子写；缓存命中不消耗积分；mock 不计数。
- `data/` 已被 `.gitignore` 忽略；测试一律用 `tmp_path` / 临时目录（`tests/conftest.py` 把缓存指向临时目录，
  `tests/{ui,integration,e2e,acceptance}/conftest.py` 把 DB/缓存指向 `tmp_path`）；
  演示脚本默认写 `data/demo_*.db` / `data/demo_report_*.md`（可用 `--db/--report` 改到 `/tmp`）。

## 8. 安全与口径底线

- `.env` 不入库（`.gitignore`）；`.env.example` 列全 18 个变量且不含真实值；日志/报告/异常不打印 token 或带凭证 URL
  （T2 `ria/location/mcp_client.py::_redact`；LLM 异常消息不含 Key/URL；T9 安全验收覆盖）。
- 每个输出数字/系数挂 `SourceRef`；指数 ≠ 人数、月均 ≠ 实时；mock 数据必须标注；
  `CostParams.extras["defaults_used"]=True` 时成本明细/参数来源标为「参数表单值（初始为示例默认值，需按实际核实）」（assumption），
  报告附「参数来源声明」并产生 `COST_DEFAULTS_USED` 风险；核对后（`False`）回到用户输入口径。
- AI 推断值未确认不得进入计算/报告（`Slot.status` + `confirm_fields` / `reject_fields` 门禁，`confirmed_payload()` 只含已确认）；
- LLM 不参与数值计算，确定性代码算钱；`app.py` / `ria/ui` 不写财务公式、不直连 SQLite、不发网络请求；
- 报告与界面固定免责声明「不构成投资建议」，禁用绝对化承诺词（T6 `FORBIDDEN_ABSOLUTE_WORDS` + `soften_absolute_wording`；
  对比表文本与结构化输出同样软化，D6 已修复）；
- 真实 MCP 调用受缓存 + 额度保护（`RIA_LOCATION_MAX_CALLS` / `MAX_CREDITS`）与显式开关约束（`RIA_REAL_MCP`）；
  详细轮换与密钥扫描方法见 `docs/SECURITY.md`；`scripts/smoke.sh` 第 6 步自动做密钥与 `.env` 检查。

## 9. 交付状态与已闭环缺陷

**交付状态（P2 收尾）**：全部工作包（T0–T9 + P0/P1/P2 决策链路升级）已交付。

- T0 契约与基线；T1–T6 六个模块；T7 中文 5 视图（`app.py` → `ria/ui/` 11 个模块，`tests/ui` 43 条 AppTest 含 P0/P1/P2）；
  T8 文档 / `scripts/demo.py` / 依赖与安全基线；T9 `tests/integration|e2e|acceptance`（P2 后 94 条）、`scripts/smoke.sh`、`docs/ACCEPTANCE.md`。
- 全量测试 **1208 passed**（unit 1050 · ui 43 · integration 20 · e2e 1 · acceptance 94；0 failed / 0 xfailed），
  覆盖率 **TOTAL 89%**（P2 新模块：`lifecycle.py` 91% / `ranking.py` 95% / `calibration_feedback.py` 96%；P1 模块保持 ≥90%）；
  `bash scripts/smoke.sh` **6/6 PASS**；`python3 main.py` 基线不变；`scripts/demo.py`（12 步含 P2 三大能力）退出码 0；
  `docs/ACCEPTANCE.md` 23 项清单 + P0/P1/P2 补充验收全部 PASS；`ria/contracts.py` 全程 0 改动，零新增第三方依赖。
- **P2 分层约束**：`ria/plans/` 不 import `ria.revenue / ria.report / ria.calc`；`ria/ui/` 不直连 SQLite、不发网络请求、不写财务公式；
  `ria/calc/lifecycle.py` 与 `ria/report/ranking.py`、`ria/revenue/calibration_feedback.py` 均为纯函数/纯标准库（关键计算仅用 `math`）。

**已闭环的衔接缺陷 / 复核需求**：

| 编号 | 归属 | 处置 |
|---|---|---|
| D1 | T3 | 默认未校准（相对热度=1.0 + 警告）；品类配置锚点默认不生效（`use_category_anchor` opt-in） |
| D2 | T4 | 「不想冒太大风险」→ conservative、「家人帮我看店」→ part_time 等自然表达覆盖 |
| **D3** | T1（+T7 对齐） | **已修复**：`compute` 通过 `revenue_inputs_order_value_is_valid` 探针，在提供有效 `revenue_inputs`（客单价三档均 > 0 且合法）时允许 `params.average_order_value == 0`（负值仍拒绝）；`validate_params(params, *, allow_zero_order_value=False)` 同步支持。界面与 `scripts/demo.py` 的 `daily_customers / average_order_value` 默认 0（不冒充用户锚点），由 T3 品类基准 / 消费画像或参考店校准决定；无需再回填 est 中值。无有效营收区间且未手工填写时仍给中文校验错误与引导 |
| D5 | T6 | **已修复**：品牌为占位词（`待定`/未定/TBD 等）时报告标题回退品类（如「奶茶 开店投资分析报告」），品类也缺失时回退「餐饮项目」 |
| **D6** | T6（+advice） | **已修复**：对比表列标签/行标签/单元格/差值统一 `soften_absolute_wording`；否定句上下文中性化（「不是保证值」→「不构成承诺」），`保证(?!金)` 保护「保证金」行业术语；`to_dict()` 同样无禁用词；T9 原 xfail 用例已转 PASS（不再 xfail） |
| R3 | T1/T6/T7 | **已修复**：`defaults_used` 语义贯通——界面初始示例默认值（`True`）→ 勾选核对后 `False`；T1 来源标注；T6 `COST_DEFAULTS_USED` 风险 + 报告「参数来源声明」+ `meta["defaults_used"]`；`scripts/demo.py` 同步为 `True` |
| R4 | T7 | **已修复**：界面画像规则展示用 `apply_profile_rules(profile, params, calc=calc)`，含 `budget_over`，与报告 `applied_rules` 集合一致 |

**残余观察项（非阻断）**：

- 真实 MCP / 真实 LLM 在线冒烟为可选、默认不执行（W1 T2 已做 5 次只读探测、累计 3.0 积分，记录于 `docs/notes/T2.md`）；
  T7 曾记录 1 次手工 AppTest 探索误触发的真实 MCP 抓取（未打印/记录 token，临时缓存已删除），详见 `docs/notes/T7.md` §7。
- AppTest 不执行浏览器端下载/Plotly 悬浮交互，已用 session_state 下载载荷 == `report.markdown` + 纯函数单测补强。
- T2 夹具 `dining_consumption_level` 为价格段桶键，T3 客单价倾斜度回落到 `consumption_level`；默认未校准路径下 mall/community 日客流接近
  （约 96 vs 100 人/日），差异主要体现在成本结构、参考店校准与消费画像（见 `docs/DEMO.md`）。
- 历史文档（`docs/notes/T0.md`、`T2.md` 与 `项目完成度评估.md`）保留对已删除根目录遗留脚本 `test_amap.py` 的早期记录（W3 已删除，原因见 `docs/notes/T8.md` 第 11 节）。

---

## 10. 依赖与工具链（uv）

- **依赖管理统一采用 uv**（WSL 已安装 `uv`）：
  - `pyproject.toml`：`[project].dependencies`（运行依赖：streamlit / pandas / plotly / requests / python-dotenv / PyYAML，固定版本）与
    `[dependency-groups].dev`（pytest / pytest-cov）；`[tool.uv] package = false`（应用项目，不构建 wheel）。
  - `uv.lock`：`uv lock` 生成的锁定文件（提交入库）；`uv sync --frozen` 按锁文件准备仓库内 `.venv/`，`uv run python …` 自动使用该环境。
  - `requirements.txt` / `requirements-dev.txt` 是同一份固定版本的镜像（供非 uv 环境 / 纯 `uv pip` 安装使用），
    验收测试 `tests/acceptance/test_acceptance_docs.py::test_item26_*` 校验其版本与实际安装一致。
- Python 版本要求：`requires-python = ">=3.11"`（本项目在 Python 3.12 上验证；`pandas==3.1.2` 等依赖不支持 3.10）。
- 系统 Python 无 `pip`/`ensurepip`：纯标准库路径（`main.py`、`ria.contracts`、`ria.calc`、`ria.agent` 等）可直接 `python3` 运行；
  其余命令走 `uv run` 或 `.venv/bin/python`。


---

## 9. 前端换栈架构（F0–F11，2027-01）

### 9.1 运行时拓扑

```text
Browser
  └─ React 19 + TypeScript 5 SPA (frontend/src/, Vite 6 build → frontend/dist/)
        └─ fetch /api/v1/*（类型安全 client + 中文错误解析）
              └─ FastAPI (ria/api/app.py) + Uvicorn
                    ├─ routers: meta / dialogue / location / calc / plans / reports
                    ├─ 编排层: ria/ui/flows.py + ria/ui/display.py（纯 Python，零 UI 框架依赖）
                    └─ 领域层: ria/agent · location · revenue · scenarios · calc · report · plans
                          └─ SQLite（ria/plans/service.py） + 位置缓存（ria/location/cache.py）
```

- **单命令入口**：`app.py` 检查 `frontend/dist/index.html` 后调用 `uvicorn.run("ria.api.app:app", host=RIA_HOST, port=RIA_PORT)`（默认 `127.0.0.1:8000`）；FastAPI 通过 `StaticFiles` / SPA fallback 托管构建产物。
- **开发模式**：`uv run uvicorn ria.api.app:app --reload` + `cd frontend && npm run dev`（Vite 代理 `/api` → `127.0.0.1:8000`）。
- **契约冻结**：`ria/api/schemas.py`（Pydantic v2 请求/响应模型）与 `frontend/src/types/api.ts` 一一对应；错误统一为 `{error:{code,message,hint,field}}`，`RiaValidationError→422`、`RiaNotFoundError→404`、`RiaUnavailableError→503`、未确认 apply→`409 CONFIRMATION_REQUIRED`、重复实绩→`409 DUPLICATE_RECORD`。
- **零业务重写红线**：`ria/contracts.py` 与 `ria/{calc,revenue,report,plans,location,agent,scenarios}` 全程只读不改；API 与前端不写财务公式、不直连 SQLite、不绕过 `ria.location` 发网络请求；`ria/ui/flows.py`、`ria/ui/display.py` 保留并被 API 与评测脚本复用。
- **前端结构**：`frontend/src/styles/tokens.css` + `global.css`（亮底 `#f7f7f8`、白卡、黑药丸唯一重物、暖橙 `#ff6a3d` 标点、`prefers-reduced-motion` 完整降级）；`store/workspace.tsx` 跨 5 视图共享状态；`components/ui` / `shared` / `charts`；`views/{dialogue,location,calc,report,history}`。
- **图表套件**：11 个纯 SVG 中文交互图表（现金流时间轴、三情景、24h 客流、日型客流、分布占比、TGI、龙卷风、蒙特卡洛直方图、帕累托散点、雷达、归因瀑布），`role="img"` + 中文 `aria-label` + 悬浮/键盘 Tooltip。
- **测试与门禁**：pytest（单元/API/UI 纯函数/集成/HTTP E2E/验收）+ Vitest（组件/图表/视图）+ Playwright（full-flow、p0-p1-p2、errors、visual-motion-gates：1440×900 与 390×844、0 横向溢出、0 console error、0 外网请求、reduced-motion 全可见、首屏 JS gzip < 200KB）。
- **视觉原型**：`frontend/prototype/index.html` 保留为视觉对照基准（不参与构建）。
