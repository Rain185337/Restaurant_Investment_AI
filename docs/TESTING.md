# 测试说明（TESTING）

> 覆盖清单 **27（自动化测试）**、**25（测试说明）**、**26（可复现验证）**。
> 原则：**默认全离线**（`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_REAL_MCP=0`、`RIA_DATA_MONTH=202609`），
> pytest / Vitest / Playwright 不访问真实 MCP、不调用 LLM、不连外网；数据库与位置缓存写入 `tmp_path` / 临时目录；
> 真实 MCP 冒烟只在显式 `RIA_REAL_MCP=1` 的独立脚本中执行（默认跳过，≤5 次只读请求）。
> 前端换栈（F0–F11）后：pytest（单元 / API / UI 纯函数 / 集成 / HTTP E2E / 验收）+ Vitest（组件 / 图表 / 视图）+
> Playwright（真实浏览器 E2E 与视觉/动效/无障碍门禁）全部离线；`bash scripts/smoke.sh` 为 6/6 PASS。

## 1. 环境与统一命令

依赖管理统一采用 **uv**：依赖声明在 `pyproject.toml`，锁定在 `uv.lock`，`uv sync --frozen` 准备项目 `.venv/`（Python 3.12）；
前端构建与 E2E 需要 Node 20+ 与 npm（仅构建/测试期）。所有命令在仓库根目录执行（前端命令在 `frontend/`）：

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI

# 准备环境（按 uv.lock 安装运行 + 开发依赖）
uv sync --frozen

# 一键离线冒烟（6 步：环境 → 全量 pytest → main.py 基线 → demo.py → 前端构建+FastAPI/SPA+Playwright → 密钥扫描）
bash scripts/smoke.sh

# 全量 pytest（离线）
uv run python -m pytest -q

# 分层 pytest
uv run python -m pytest tests/unit -q                       # 领域纯函数模块单测
uv run python -m pytest tests/api -q                        # FastAPI 路由契约与错误路径（httpx TestClient）
uv run python -m pytest tests/ui/test_ui_helpers.py -q      # 保留的纯 Python display / flows 编排单测
uv run python -m pytest tests/integration -q                # 契约 + 服务层集成
uv run python -m pytest tests/e2e -q                        # HTTP/TestClient 端到端全流程
uv run python -m pytest tests/acceptance -q                 # 验收矩阵 + 依赖/文档/UI 自检

# 覆盖率（pyproject.toml 已配置 source=["ria"], branch=true）
uv run python -m pytest -q --cov=ria --cov-report=term-missing

# 旧 API / 命令行基线回归（0.4 节数值 0 漂移）
uv run python -m pytest tests/unit/test_calc_legacy.py -q
python3 main.py

# 纯命令行离线演示（全流程）
uv run python scripts/demo.py --no-report

# 前端：类型检查 / Vitest / 生产构建 / Playwright E2E + SKILL.md §9 门禁
cd frontend
npm ci
npm run typecheck
npm run test
npm run build
npx playwright test
```

- 开发期热更新：终端 1 `uv run uvicorn ria.api.app:app --reload --port 8000`；终端 2 `cd frontend && npm run dev`（Vite `:5173` 代理 `/api`）。
- 生产/离线单命令：`cd frontend && npm run build && cd .. && uv run python app.py`（Uvicorn 托管 FastAPI + `frontend/dist`，默认 `127.0.0.1:8000`）。
- `tests/conftest.py` 已 `setdefault` 离线环境变量（`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_DATA_MONTH=202609`），
  并把 `RIA_LOCATION_CACHE_PATH` 指向临时目录；`tests/{api,ui,integration,e2e,acceptance}/conftest.py` 固定 `RIA_REAL_MCP=0`、数据库/缓存指向 `tmp_path`。
- 系统 `python3` 可直接导入 `ria.contracts`、`ria.calc`、`ria.agent`、`main.py`（纯标准库路径）；涉及 FastAPI / PyYAML / requests 的路径用 `.venv/bin/python` 或 `uv run python`。

## 2. 测试分层（最终实际状态）

| 层级 | 归属 | 位置 | 内容 | 联网 |
|---|---|---|---|---|
| 契约测试 | Lead（T0）+ T9 | `tests/unit/test_contracts.py` + `tests/integration/test_contracts_*.py` | 契约类型/常量/序列化/校验；`LocationProvider` 协议与 `SiteSnapshot` 规范键；冻结签名；旧 API 兼容与 `main.py` 子进程基线 | 否 |
| 模块单测 | T1–T6 | `tests/unit/test_*.py` | 纯函数/规则/状态机/存储/Provider；正常 + 边界 + 错误（中文 `RiaValidationError` 断言） | 否 |
| API 测试 | F1/F2 | `tests/api/**` | `/api/v1/*` 全部端点：对话确认门禁、位置 mock/MCP 503、测算 P0/P1/P2、版本/确认/回退/对比、投后实绩 409 与 replace、报告中文文件名下载；全部 httpx TestClient + `tmp_path` 隔离 | 否 |
| UI 纯函数测试 | T7/F10 | `tests/ui/test_ui_helpers.py` | `ria/ui/display.py` 与 `ria/ui/flows.py` 中文展示/区间/规则表/编排纯函数（不再有 AppTest） | 否 |
| 集成测试 | T9 | `tests/integration/**` | mock snapshot → `estimate` → `apply_profile_rules` → `compute` → `evaluate_risks` → `PlanService` 保存/确认/对比/回退/应用 → 读回一致 → `build_report` | 否 |
| HTTP E2E | F11 | `tests/e2e/**` | 通过 httpx/TestClient 驱动真实 FastAPI 全流程（对话→点位→模板/改租金→保存 v1/v2→对比/回退→未确认 apply 409→确认/应用→报告下载）；无旧 UI 框架依赖 | 否 |
| 前端 Vitest | F3–F9 | `frontend/src/__tests__/**` | UI 组件/共享组件/Hooks/格式化 + 11 个纯 SVG 图表 + 5 个业务视图（mock `@/api/client`） | 否 |
| Playwright E2E + 门禁 | F11 | `frontend/e2e/**` | `full-flow.spec.ts` / `p0-p1-p2.spec.ts` / `errors.spec.ts` / `visual-motion-gates.spec.ts`：真实 Chromium + 真实 FastAPI/SPA，离线护栏 0 外网请求 | 否 |
| 验收矩阵 | T9/F11 | `tests/acceptance/**` | 清单 7、8、10–30 逐项（矩阵 44 + 基线回归 8 + 安全 4 + 文档 3 + UI 2）；7 项基线（1–6、9）回归；前端换栈验收与门禁自检 | 否 |
| 冒烟脚本 | T9/F11 | `scripts/smoke.sh`（6 步） | 一键离线：环境检查 → 全量 pytest → `main.py` 基线 → `scripts/demo.py --no-report` → 前端构建 + FastAPI/SPA `/api/v1/health` 与 `/` + Playwright 无头冒烟 → 密钥与 `.env` 安全检查；中文分节 + PASS/FAIL 汇总，失败退出非 0 | 否（默认） |
| 真实 MCP 冒烟 | T2（可选） | `ria/location/mcp_probe.py`、`scripts/record_fixtures.py` | 显式 `RIA_REAL_MCP=1`、只读、≤5 次探测 / ≤12 次取数、记录积分（详见 `docs/FIXTURES.md` 第 4 节） | 是（可选，默认跳过） |
| 真实 LLM 冒烟 | — | 无（LLM 仅离线注入测试） | `tests/unit/test_agent_llm.py` 用注入 `http_post` 验证请求形状/JSON 白名单/超时回落 | 否 |

### 2.1 `scripts/smoke.sh` 的 6 个步骤（`bash scripts/smoke.sh`）

脚本 `set -euo pipefail`，以 `mktemp -d` 创建临时目录并在退出时清理；默认导出
`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_REAL_MCP=0`、`RIA_DATA_MONTH=202609`、`RIA_DB_PATH/RIA_LOCATION_CACHE_PATH` 指向临时目录。

| 步骤 | 名称 | 检查内容 |
|---:|---|---|
| 1/6 | 环境检查 | `.venv/bin/python` 存在；可导入 pytest / fastapi / uvicorn / pydantic / httpx / yaml / dotenv / requests；确认 streamlit 已不可导入；npm 与 `frontend/node_modules` 就绪；打印离线开关 |
| 2/6 | 全量测试 | `.venv/bin/python -m pytest -q`（全绿） |
| 3/6 | 旧基线回归 | `python3 main.py` 输出含 305000 / 81000 / 63850 / 17150 / 17.784256 / 101.14 / 54615.38 / 5000 / 29624 / 5324 |
| 4/6 | 离线演示 | `.venv/bin/python scripts/demo.py --db <tmp>/demo.db --no-report` 退出码 0；输出含「示例数据」「不是人数」「不构成投资建议」 |
| 5/6 | 前端构建 + FastAPI/SPA + Playwright 无头冒烟 | `npm run build` 生成 `frontend/dist`；短时启动 `app.py` 探测 `/api/v1/health` 与 `/` 均 200；`npx playwright test e2e/full-flow.spec.ts` 无头核心冒烟；清理临时进程 |
| 6/6 | 密钥与 `.env` 安全检查 | `.env` 被 git 忽略且未入库；`.env.example` 敏感项留空；读取本地 `.env` 敏感值做全仓比对（不打印值）0 命中；无 `.env` 时跳过值比对 |

输出 PASS/FAIL 汇总行与退出码（全通过 0）。失败不中断后续步骤，最后统一判定并退出非 0。

### 2.2 前端换栈测试与验收门禁（F11）

- **Vitest**：`cd frontend && npm run test` 覆盖 Design System 组件、Hooks/格式化、11 个 SVG 图表边界、5 个业务视图交互（测试文件位于 `frontend/src/__tests__/`）。
- **Playwright E2E**：`cd frontend && npx playwright test` 自动启动/复用本地 FastAPI+SPA（默认 `127.0.0.1:8010`，临时 DB/缓存、强制离线），包含：
  - `full-flow.spec.ts`：对话原句 → 待确认确认 → 2 候选点 mock 查询 → 社区店模板 + 改租金自动重算 → 保存 v1（confirmed）→ 商场店 v2（draft）→ 对比 → 回退 v3 → 未确认 v3 apply 被拒 → 确认/应用 → 生成报告并验证真实中文 Markdown 下载；
  - `p0-p1-p2.spec.ts`：位置诊断/peer/招商核验、实地踩点硬伤拦截、双渠道/淡旺季/蒙特卡洛、多点位帕累托/雷达、租约生命周期 NPV/IRR、投后实绩录入/四维瀑布/转参考店；
  - `errors.spec.ts`：非法统计月份、MCP 503 一键切回 mock、参数 422 中文校验、未确认应用 409 中文拒绝；
  - `visual-motion-gates.spec.ts`：1440×900 与 390×844 全 5 视图 0 横向溢出 / 0 console error / 0 pageerror / 0 外网请求、`prefers-reduced-motion: reduce` 下 `[data-reveal]` 全部 opacity==1、键盘 Tab/Enter/Escape、构建产物首屏 JS gzip < 200KB。
- **截图与性能存证**：门禁运行在 `frontend/test-results/screenshots/{desktop,mobile}/` 写入 5 视图截图；构建产物体积可在测试日志查看（首屏 JS gzip 约 166KB）。
- **验收自检**：`tests/acceptance/test_acceptance_ui.py` 校验 Web API 全流程与 Playwright 规格/门禁关键字；`tests/acceptance/test_acceptance_docs.py` 校验依赖固定、旧栈移除与文档命令一致。

## 3. 模块单测清单（`tests/unit`，**792** 条）

| 模块（归属） | 文件（用例数） | 小计 |
|---|---|---:|
| 契约（Lead/T0） | `test_contracts.py`（26） | 26 |
| 计算引擎（T1） | `test_calc_engine.py`（43）、`test_calc_validation.py`（57）、`test_calc_defaults.py`（26）、`test_calc_legacy.py`（19）、`test_calc_sensitivity.py`（16） | 161 |
| 位置层（T2） | `test_location_validation.py`（52）、`test_location_provider.py`（28）、`test_location_mcp_client.py`（21）、`test_location_cache.py`（20）、`test_location_amap.py`（19）、`test_location_normalize.py`（16）、`test_location_registry.py`（13）、`test_location_codes.py`（11）、`test_location_charge.py`（10） | 190 |
| 营收模型 / 场景（T3） | `test_revenue_model.py`（19）、`test_revenue_calibration.py`（16）、`test_revenue_adjustments.py`（10）、`test_revenue_t2_fixtures.py`（5，D1 回归）、`test_scenarios.py`（22） | 72 |
| 对话抽取（T4） | `test_agent_extract.py`（149）、`test_agent_dialogue.py`（33）、`test_agent_llm.py`（19） | 201 |
| 方案库（T5） | `test_plans_service.py`（24）、`test_plans_compare.py`（7） | 31 |
| 报告 / 规则 / 风险（T6） | `test_report_builder.py`（62）、`test_report_risks.py`（24）、`test_report_rules.py`（18）、`test_report_advice.py`（7） | 111 |
| **合计** | 29 个测试文件 | **792** |

分层其余部分（**119** 条）：`tests/ui` 38（`test_ui_helpers.py` 17、`test_app_dialogue.py` 7、`test_app_errors.py` 7、`test_app_views.py` 4、`test_app_flow.py` 3）；
`tests/integration` 20（`test_contracts_provider.py` 6、`test_contracts_services.py` 7、`test_pipeline.py` 7）；
`tests/e2e` 1（`test_full_flow_e2e.py`）；`tests/acceptance` 60（`test_acceptance_matrix.py` 44、`test_baseline_regression.py` 8、`test_acceptance_security.py` 4、`test_acceptance_docs.py` 3、`test_acceptance_ui.py` 1）。

重点覆盖点（可直接对照各 `docs/notes/T#.md`）：
- **T1**：旧 API 基线逐项断言；新增成本项默认 0；折旧/爬坡/累计回本；负净利/0 客流；`revenue_inputs` 三档；
  D3（有效 `revenue_inputs` 时允许 `params.average_order_value == 0`，无有效区间/负值仍中文拒绝）；`defaults_used` 来源标注
  （`CostItem.source` / `CalcResult.sources` 由 `SourceRef.user` 变为 `SourceRef.assumption("参数表单值（初始为示例默认值，需按实际核实）")`）；
  校验中文错误；自适应档位（基准 150 与 500）；龙卷风排序与缺失 swing；预算评估。
- **T2**：Provider 协议与两站点快照差异；参数校验（月份/半径/WKT/代码/时段/画像标签/200 条上限）；真实返回→规范键；
  代码字典（`050300`/`060101` verified，品牌不收录）；缓存键/TTL/失效/额度保护/命中不重复调用/积分累计（`test_location_charge.py`）；
  MCP 客户端脱敏与错误映射；`RIA_REAL_MCP=0` 硬关闭与 pytest 联网保护；高德 REST 分页/分类统计/无 key 降级；`tool_registry.json` 结构与密钥扫描。
- **T3**：参考店校准/显式锚点/未校准三优先级；默认不生效的品类配置锚点（D1 回归）；竞争单调不增；可达修正与店型权重；
  消费画像有限调整；T2 夹具端到端；场景模板字段与来源完整性、`build_plan_draft`。
- **T4**：18 条代表性中文语句、纠正句、确认/拒绝/默认回复、短回答归一、多轮追问；确认门禁；LLM 适配器（离线注入、异常回落、确认/拒绝不调用 LLM）；
  `test_default_handle_message_never_calls_network`；D2 回归（「不想冒太大风险」→ conservative、「家人帮我看店」→ part_time）。
- **T5**：SQLite 往返、版本隔离与自增、入参规范化、确认审计幂等、未确认 apply 拒绝、回退生成新版本（parent 链、历史不变）、
  对比行/delta/highlights/warnings、不可回本与缺 calc 退化、对比只读。
- **T6**：画像规则确定性/顺序/未知枚举；**16 类风险码**（含 `COST_DEFAULTS_USED` 的触发与不触发、`defaults_used` 回落 `calc.params_snapshot`）；
  报告 12 章节与 `[S#]` 来源编号；品牌占位回退品类（D5）；绝对词零命中（含带 comparisons 的对比表与结构化 `to_dict()`，D6）；
  措辞软化（`不是保证值`→`不构成承诺`、`保证(?!金)` 保护行业术语）；`defaults_used` 的假设/附录声明/`meta["defaults_used"]`（R3）。
- **T7（`tests/ui`）**：5 视图 AppTest；mock 全流程；参考店校准；`defaults_used` 勾选与徽标；`budget_over` 规则与报告一致；
  错误路径；纯函数/编排（格式化、编辑解析、对比表、下载文件名、Plotly 中文轴、保存/确认/应用/回退/审计往返）。
- **T9（integration / e2e / acceptance）**：契约（Provider / 服务签名 / 旧 API / `main.py`）、集成流水线（含 D3/D6 回归）、
  AppTest 全流程 E2E、23 项验收矩阵与 7 项基线回归、安全扫描（`.env` 未入库 / 全仓 0 命中 / 脱敏 / mock 标识）、文档/依赖/测试分层自检。

## 4. 关键回归基线（0.4 节）

`tests/unit/test_calc_legacy.py` 与 `tests/acceptance/test_baseline_regression.py` 逐项固化（容差 `1e-6`），`python3 main.py` 输出与改造前一致：

| 指标 | 基线值 |
|---|---|
| 初始投入合计 | 305,000（80,000 + 30,000 + 60,000 + 100,000 + 15,000 + 20,000） |
| 月营收 / 月总成本 / 月净利 | 81,000 / 63,850 / 17,150（净利率 21.17%） |
| 静态回本 | 17.7842565598 个月 |
| 月 ROI / 年化 ROI | 5.623% / 67.475% |
| 保本日客流（取整） | 101.1396 → 102 |
| 月保本营收 | 54,615.3846 |
| 固定月成本 | 35,500 |
| 预算 300,000 | `over`，超支 5,000 |
| 三情景净利（乐观/中性/悲观） | 29,624 / 17,150 / 5,324 |
| 三情景回本 | 10.2957 / 17.7843 / 57.2878 个月 |

> 与旧版的有意差异（已写入 `docs/MODEL.md` 第 8 节）：参数校验更严格；敏感性档位围绕基准自适应
> （基线 150 → 90/120/150/180/210，`main.py` 敏感性与旧版不同属预期）；保本失败分支 `message` 中文。
> 其余旧 API 数值结果在默认参数下不变。

## 5. 覆盖率目标与实测（W3 最终）

目标（`并行开发计划.md` 第 6 节）：**calc / revenue / plans ≥ 85%**，**agent / report ≥ 80%**。

实测（`.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing`，**1208 passed**，含 unit/UI/集成/E2E/验收全部用例；下表为 P2 后实测重点模块，`TOTAL 89%`）：

| 模块 | 实测覆盖率（行+分支） | 关键文件 | 目标 | 结论 |
|---|---|---|---|---|
| `ria.calc` | **95.5%** | engine 97% / validation 96% / defaults 83% | ≥ 85% | ✅ |
| `ria.revenue` + `ria.scenarios` | **89.1%** + **92.4%** | model 89% / benchmarks 100% / templates 92% | ≥ 85% | ✅ |
| `ria.plans` | **95.8%** | compare 96% / service 95% / schema 97% | ≥ 85% | ✅ |
| `ria.agent` | **85.1%** | dialogue 91% / extract 82% / fields 82% / llm 85% / state 89% | ≥ 80% | ✅ |
| `ria.report` | **86.7%** | rules 94% / risks 87% / builder 87% / advice 84% / config 79% / formatting 74% | ≥ 80% | ✅ |
| 参考：`ria.location` / `ria.ui` / `ria.contracts` | 84.0% / 83.3% / 92.5% | `mcp_probe` 39%（手工脚本，不纳入默认测试） | 未单列 | 参考 |
| **TOTAL（P2 后）** | **89%**（16,079 statements，缺 1,410 行；6,520 branches）；P2 新模块：`ranking.py` 95% / `calibration_feedback.py` 96% / `lifecycle.py` 91%；P1 新模块：`channels.py` 99% / `field_audit.py` 99% / `montecarlo.py` 97% / `cashflow.py` 92% | — | — | — |

如后续新增/调整测试导致覆盖率变化，以 `--cov-report=term-missing` 的实测为准。

## 6. 离线默认与真实 MCP 冒烟（默认跳过）

- **默认离线**：`tests/conftest.py` 设置 `LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_DATA_MONTH=202609`，并把
  `RIA_LOCATION_CACHE_PATH` 指向临时目录；`tests/{ui,integration,e2e,acceptance}/conftest.py` 固定 `RIA_REAL_MCP=0` 与 `tmp_path` 数据库/缓存。
  `tests/unit/test_agent_llm.py::test_default_handle_message_never_calls_network` 用 monkeypatch 禁止 `urlopen`；
  MCP 客户端测试注入离线 `transport` 不发网络请求；`tests/unit/test_location_mcp_client.py` 覆盖 `RIA_REAL_MCP=0` 硬关闭与 pytest 默认禁止联网。
- **真实 MCP 冒烟（可选、默认跳过）**：`ria/location/mcp_probe.py` 与 `scripts/record_fixtures.py` 都必须显式 `RIA_REAL_MCP=1`；
  未设置时直接中文提示并退出（不发起请求）。`mcp_probe` 单次运行硬上限 `MAX_REQUESTS = 5`（含 initialize/tools/list）；
  两者都不在 pytest 收集范围（`testpaths=["tests"]`，文件名不以 `test_` 开头）。详见 `docs/FIXTURES.md` 第 4 节。
- **`RIA_REAL_MCP` 语义（`ria/location/provider.py::McpLocationProvider._assert_network_allowed`）**：
  `0/false/no/off` → 硬关闭真实调用（中文 `RiaUnavailableError` 提示切回 mock，验收/演示环境使用）；
  `1/true/yes/on` → 允许真实调用（也是两脚本的联网门禁与 pytest 内真实冒烟开关）；
  未设置 → 非测试环境下按凭证正常调用；pytest 环境默认拒绝真实联网。仅读进程环境变量，不从 `.env` 自动加载。
- **真实 LLM**：本仓库不提供真实联网的 LLM 冒烟脚本；LLM 仅通过注入 fake / `http_post` 在单测中验证，缺 key 时回落规则抽取。
- **真实取数记录**：W1 T2 完成 5 次只读探测（`initialize`、`tools/list`、`place_text`、点位数量 0.5 分、围栏常驻 2.5 分，累计 3.0 积分 / 3000），记录于 `docs/notes/T2.md` §2；W3 验收不执行真实 MCP 在线冒烟。

## 7. 验证「可复现」的步骤（与 README 一致）

```bash
# 1) 一键离线冒烟（推荐评审第一步）
bash scripts/smoke.sh

# 2) 全新虚拟环境（uv 原生方式：按 uv.lock 锁定版本安装到指定环境目录）
UV_PROJECT_ENVIRONMENT=/tmp/ria-verify uv sync --frozen
/tmp/ria-verify/bin/python -m pytest -q
/tmp/ria-verify/bin/python scripts/demo.py --db /tmp/ria_verify_demo.db --no-report
/tmp/ria-verify/bin/python main.py
# 备选（不依赖 uv.lock，直接按 requirements-dev.txt 安装）：
# uv venv /tmp/ria-verify --python 3.12 && uv pip install --python /tmp/ria-verify/bin/python -r requirements-dev.txt

# 3) 系统 Python 旧基线（纯标准库路径）
python3 main.py

# 4) 前端构建 + FastAPI/SPA 短时启动检查（本机有 HTTP(S)_PROXY，curl 需 --noproxy '*'）
cd frontend && npm ci && npm run build && cd ..
RIA_REAL_MCP=0 LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none \
  RIA_DB_PATH=/tmp/ria_ui_smoke.db RIA_LOCATION_CACHE_PATH=/tmp/ria_ui_cache.json \
  RIA_PORT=8599 uv run python app.py &
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8599/api/v1/health
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8599/
# 验证后 kill 该进程并删除 /tmp 下临时文件；Playwright：cd frontend && npx playwright test
```

全新 venv 与 FastAPI/SPA 启动的完整记录见 `docs/ACCEPTANCE.md` §2/§12 与 `docs/notes/F11.md`。

## 8. 排错速查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: fastapi/uvicorn/pydantic/yaml/requests` | 没用项目虚拟环境 | 先 `uv sync --frozen`，改用 `uv run python -m pytest` / `uv run python scripts/demo.py` |
| `RiaValidationError: 客单价必须大于 0` | 既没有有效的位置营收区间（`revenue_inputs`），也未手工填写日客流/客单价 | 先「点位与位置数据」查询点位快照（接入营收区间后允许 `params.average_order_value == 0`，D3 已修复），或在「月度经营」填写日客流/客单价；无快照套用模板时同理 |
| `RiaValidationError: 面积必须大于 0` / 食材率 / 员工数等中文校验错误 | 参数非法 | 按中文提示修正；界面错误会直接展示，`ria.calc.validate_params` 可单独调用 |
| `未找到任何内置示例夹具` | 删了 `ria/location/fixtures/*.json` 或 `fixture_dir` 指错 | 恢复内置夹具；不要提交 `recorded_*.json` 覆盖示例 |
| 真实 MCP 模式报「未配置凭证」/ `RiaUnavailableError` | `.env` 缺 `AMAP_MCP_URL/AMAP_MCP_TOKEN`、凭证失效、或进程环境 `RIA_REAL_MCP=0` 硬关闭 | 切回 `LOCATION_PROVIDER=mock`；按 `docs/SECURITY.md` 第 5 节核对/轮换；检查是否设置了 `RIA_REAL_MCP=0` |
| `mcp_probe` / `record_fixtures` 报「拒绝联网」 | 未设置 `RIA_REAL_MCP=1` | 正常保护；确需取数时显式设置并先用 `--dry-run` |
| Playwright 端口冲突 / 浏览器缺失 | 默认 8010 端口被占用或未安装 Chromium | 设 `RIA_E2E_PORT` 或释放端口；执行 `cd frontend && npx playwright install chromium`；健康检查加 `--noproxy '*'` |
| 测试或演示在 `data/` 生成文件 | 手工脚本/直接调用 `get_provider()` 未传 `cache_path` | 测试已由 `tests/conftest.py` 隔离缓存；演示默认写 `data/`（已忽略），可用 `--db /tmp/...`；`data/` 不入库 |
| 报告里出现 `COST_DEFAULTS_USED` 风险 | 成本参数为表单初始示例默认值（`defaults_used=True`） | 界面上勾选「成本参数来源核对」后重算/保存（`defaults_used=False`）即可消除，见 `README.md` Q9 |
