# 餐饮开店选址与投资测算 Agent

> 面向餐饮加盟商（尤其首次开店者）的**中文对话式选址投资测算工具**：用自然语言说清开店想法 → 追问与确认 →
> 结合位置数据（云睿 MCP / 离线 mock 示例）给出有来源标记的经营假设 → 确定性测算投入、月度 P&L、回本、盈亏平衡、
> 三情景与敏感性 → 多方案对比 / 版本保存回退 / 确认后应用 → 导出带来源与免责的中文投资分析报告。
>
> ⚠️ 输出为**基于假设的估算与区间**，不是收益保证、不是实时数据、**不构成投资建议**，不代替用户做投资决策。
> 位置数据中的「指数」是**相对指数，不是人数**；月级/月均数据**不是实时数据**。

---

## 1. 功能清单

| 能力 | 说明 | 相关代码 |
|---|---|---|
| 对话开户（中文槽位抽取 + 确认门禁） | 自然语言抽取城市商圈、品类品牌、店型面积、预算、经验、在店程度、风险偏好、成本线索；缺项追问与默认建议；AI 推断/默认值必须经确认才进入计算 | `ria/agent/`（`new_state / handle_message / next_question / confirm_fields / reject_fields`） |
| 点位与位置数据 | 候选点解析（内置 mock / 真实 MCP `amap_v3_place_text` / 高德 REST 兜底）；客群画像、日型/小时客流（相对指数）、竞争数量/密度/明细、步行可达圈；mock/实时徽标与统计月份 | `ria/location/`、`amap_service.py`、`config/location_codes.yaml` |
| 位置 → 经营假设 | 六级校准：参考店 / **实地踩点 `field_audit`**（物业红线一票否决 + 微观曝光 + 过路客流漏斗/竞品小票）/ 显式锚点 / 多点位 `peer_relative`（`estimate_batch`，按围栏面积密度归一）/ `district_relative`（行政区基准）/ 未校准（单点默认，因子=1 + 警告）；供需分母竞争 + 同品牌蚕食检测；餐饮价格区间桶客单价画像（±18%）；客群匹配/时段对齐诊断；**双渠道（堂食+外卖）拆分、骑行可达修正、门店产能上限诊断（`Q_max`，可选封顶）**；日客流/客单价/月营收低中高区间；**P2-3 投后实绩四维利润偏差归因（客流/客单价/变动成本率/固定成本 + 结构/闭合项，恒等式残差 <0.01 元）+ 经验贝叶斯自校准（默认需显式确认）+ 实绩一键转 `ReferenceStore`** | `ria/revenue/`（`estimate` / `estimate_batch` / `fit.py` / `channels.py` / `field_audit.py` / `calibration_feedback.py`）、`config/category_profiles.yaml`、`config/field_audit_rules.yaml` |
| 场景模板 | 商场店 / 社区店两套可编辑模板（面积/租金/人工/装修/加盟费/设备/竞争/营业时段/外卖占比等，逐项带来源） | `config/scenarios.yaml`、`ria/scenarios/`（`build_plan_draft`） |
| 确定性测算 | 初始投入明细与合计、月 P&L（固定+变动成本）、折旧摊销、爬坡期、静态回本 vs 累计现金流回本、ROI、完整口径保本、三情景、自适应多因素敏感性与龙卷风、预算评估、参数校验（中文错误）；**双渠道成本联动**（平台佣金仅外卖营收、包材按外卖单量，`channel_model.enabled=False` 时与 P0/旧基线 0 偏差）；**淡旺季+爬坡逐月现金流时间轴**（12 月季节系数均值=1.0，最大累计经营现金缺口/谷底/含淡旺季回本）；**纯标准库确定性蒙特卡洛**（2,000 次固定种子 ~20ms，P10/P50/P90、首年亏损概率、回本周期、流动资金击穿概率）；**P2-2 租约与加盟合同生命周期**（默认关闭；装修期 vs 免租期差额空烧、年租金递增、商场保底与抽成取高、年度续约费/强制翻新、租期覆盖比、纯标准库 NPV/年化 IRR、含/不含退押金双口径）；成本参数来源按 `defaults_used` 标注 | `ria/calc/`（`compute`、`validate_params`、`simulate_cashflow_timeline`、`run_monte_carlo`、`simulate_lifecycle_cashflow`）、`config/contract_rules.yaml`、`investment_calculator.py` |
| 画像规则 + 风险 + 建议 | 预算/经验/在店程度/风险偏好规则（before → after + 理由，含 `budget_over`）；**26 类风险码**（P1 时为 26 类）→ **P2 后 30 类风险码**（严重级/证据/建议，含 `COST_DEFAULTS_USED`、P0 5 类、P1 5 类：`PROPERTY_COMPLIANCE_BLOCK / CAPACITY_EXCEEDED / SEASONAL_CASH_CRUNCH / HIGH_LOSS_PROBABILITY / CASH_CRUNCH_PROB_HIGH`、**P2 4 类合同风险：`LEASE_SHORTER_THAN_PAYBACK / RENT_ESCALATION_SQUEEZE / PRE_OPEN_CASH_BURN_HIGH / FRANCHISE_CONTRACT_TRAP`**）；**三层决策门禁**（🔴红线拦截 / 🟡可谈判优化 / 🔵前置核实，30 类 100% 映射）；**逆向保本**；**招商话术核验**；**P2-1 多候选点位门禁优先排序 + 风险偏好四维加权 + 帕累托前沿**；条件式建议、最坏现金需求、最值得先核实的三件事；禁用绝对化承诺词；报告新增「概率压力测试（蒙特卡洛）」「淡旺季与爬坡期现金流」「双渠道营收与成本联动」「实地踩点回填」「租约与加盟合同生命周期（P2-2）」「多候选点位综合筛选与帕累托前沿（P2-1）」「投后实绩复盘与四维偏差归因（P2-3）」表并固定保留「模拟概率基于输入假设、不是真实发生概率、不构成投资建议」说明 | `config/profile_rules.yaml`、`config/category_profiles.yaml`、`config/field_audit_rules.yaml`、`config/contract_rules.yaml`、`ria/report/`（`apply_profile_rules / evaluate_risks / classify_risk_tiers / evaluate_reverse_stress / evaluate_franchise_claim / score_candidate / rank_candidates`） |
| 多方案对比 | 同方案多版本 / 跨方案对比：初始投入、月营收区间、月净利区间、回本、保本、关键风险、与基准差值、差异小结 | `ria/plans/compare.py`、`PlanService.compare` |
| 版本保存 / 回退 / 确认后应用 | SQLite 方案库（plans / versions / confirmations / **store_actuals**）；版本号自增；回退=复制成新版本（不改写历史）；`apply_version` 仅接受已确认版本并写审计；**P2-3 投后实绩录入/查询/删除**（同版本同月默认拒绝重复，`replace=True` 受控更新，随方案/版本级联删除；`ria/plans/` 不 import revenue/report/calc） | `ria/plans/`（`PlanService`、`schema.py`） |
| 中文报告 | 核心 12 章节 Markdown + P2 可选章节（P1 起含蒙特卡洛/双渠道/淡旺季/实地踩点表；P2 含租约合同生命周期表/年度汇总、多点位排序与帕累托/实地踩点优先级/谈判筹码、投后实绩复盘与归因瀑布、经验贝叶斯建议）（执行摘要、关键指标、位置依据、成本拆分、回本与保本、三情景、敏感性、画像适配、方案对比、风险与核实清单、来源/假设附录、免责声明）；每个数字带 `[S#]` 来源编号；`defaults_used` 时附「参数来源声明」；品牌为占位词（如「待定」）时标题回退品类（如「奶茶 开店投资分析报告」）；`build_report` 冻结签名保持不变，P2 排序/复盘通过 `PlanVersion.extra` 传入 | `ria/report/`（`builder.py`、`ranking.py`、`lifecycle` 消费） |
| 独立 Web 界面（5 视图） | React 19 + TypeScript + Vite 独立 SPA + FastAPI/Uvicorn REST API（`/api/v1/*`，由 `app.py` 单命令托管 `frontend/dist`）；5 视图：对话开户 / 点位与位置数据 / 测算与方案对比 / 报告 / 版本历史；自研 11 个纯 SVG 中文动效图表；含「成本参数来源核对」`defaults_used`、版本/报告徽标；**P2：租约/加盟合同面板、2–10 点位批量筛选（帕累托散点/雷达/踩点优先级/谈判筹码）、投后实绩回填/归因瀑布/贝叶斯确认/一键转参考店**；`prefers-reduced-motion` 完整降级 | `app.py` → `ria/api/app.py:app`；`ria/api/`（routers: meta/dialogue/location/calc/plans/reports）；`frontend/src/`（views/components/charts） |
| 离线演示与基线 | `scripts/demo.py` 纯命令行全流程（12 步，含 P0/P1/P2 三大能力演示）；`python3 main.py` 旧基线数值不变；`scripts/smoke.sh` 一键离线冒烟（6 步） | `scripts/demo.py`、`main.py`、`scripts/smoke.sh` |
| 自动化测试与验收 | pytest（单元 / API / UI 纯函数 / 集成 / E2E / 验收矩阵）+ Vitest（前端组件/图表/视图）+ Playwright（真实浏览器 E2E 与视觉/动效/无障碍门禁）+ 冒烟：全量 pytest 与前端测试、Playwright 均全绿；23 项未完成清单全部 PASS、7 项基线回归通过；P0（AC-1~AC-14）、**P1（P1-AC-1~P1-AC-13）** 与 **P2（P2-AC-1~P2-AC-13）** 决策链路升级验收通过（`docs/ACCEPTANCE.md` §9/§10/§11）；核心新模块覆盖率：P2 `lifecycle.py` 91% / `ranking.py` 95% / `calibration_feedback.py` 96%，P1 channels 99% / field_audit 99% / cashflow 92% / montecarlo 97%，TOTAL 89% | `tests/**`、`docs/ACCEPTANCE.md`、`scripts/smoke.sh` |

**目录结构概览**

```text
Restaurant_Investment_AI/
├── app.py                     # 单命令入口：Uvicorn 启动 FastAPI + 托管 frontend/dist SPA
├── main.py                    # 旧命令行基线示例（输出数值与改造前一致）
├── investment_calculator.py   # 旧 API 兼容壳（委托 ria.calc）
├── amap_service.py            # 高德 REST 兜底（地理编码 / 分页周边 POI）
├── ria/
│   ├── contracts.py           # 冻结的跨模块数据契约（只读）
│   ├── calc/                  # T1 确定性财务引擎（compute / validate_params / defaults）
│   ├── location/              # T2 位置数据层（MCP 客户端 / mock / 缓存 / 夹具）
│   ├── revenue/               # T3 位置 → 经营假设模型
│   ├── scenarios/             # T3 商场店 / 社区店模板
│   ├── agent/                 # T4 中文对话状态机与槽位抽取（规则 + 可选 LLM）
│   ├── plans/                 # T5 SQLite 方案库 / 对比 / 回退 / 应用
│   ├── report/                # T6 画像规则 / 风险 / 建议 / 中文报告
│   ├── api/                   # FastAPI REST API（app / schemas / errors / session_store / routers/*）
│   └── ui/                    # 仅保留纯 Python 编排与展示：flows.py / display.py
├── config/
│   ├── cost_defaults.yaml     # 成本项参考区间与默认值（示例，需核实）
│   ├── scenarios.yaml         # 商场店 / 社区店模板（模型假设）
│   ├── profile_rules.yaml     # 画像规则、风险阈值（30 类）、门禁映射、site_ranking 与建议参数
│   ├── contract_rules.yaml    # P2 合同生命周期阈值/默认值 + 经验贝叶斯参数
│   ├── category_profiles.yaml # P0/P1 品类画像、渠道/产能/季节系数
│   ├── field_audit_rules.yaml # P1 实地踩点规则
│   └── location_codes.yaml    # 餐饮/购物分类代码子集与别名
├── frontend/                  # React 19 + TypeScript 5 + Vite 6 独立前端（src / e2e / prototype）
├── scripts/
│   ├── demo.py                # 离线全流程演示（12 步，含 P2 三大能力，不依赖旧前端）
│   ├── record_fixtures.py     # 可选：真实 MCP 取数写夹具（默认拒绝联网）
│   └── smoke.sh               # 一键离线冒烟（6 步：环境 → pytest → main 基线 → demo → 前端构建+FastAPI/SPA+Playwright → 密钥扫描）
├── tests/                     # unit / api / ui(纯函数) / integration / e2e / acceptance
├── docs/                      # MODEL / DEMO / TESTING / SECURITY / FIXTURES / ARCHITECTURE / ACCEPTANCE + notes/T0–T9、P0–P2、plans
├── data/                      # 运行数据（SQLite / 缓存 / 演示输出）——已 gitignore
├── pyproject.toml             # 依赖声明（uv）+ pytest / coverage 配置
├── uv.lock                    # uv 依赖锁定文件（uv lock 生成，提交入库，保证可复现）
├── requirements.txt / requirements-dev.txt  # 与 pyproject.toml 同步的固定版本镜像（非 uv 环境用）
├── .env.example / .gitignore
```

**文档索引**：`docs/MODEL.md`（公式/口径/规则表/默认值/局限）｜`docs/DEMO.md`（商场店 vs 社区店演示脚本）｜
`docs/TESTING.md`（测试分层/命令/基线/覆盖率/冒烟）｜`docs/SECURITY.md`（凭证/脱敏/轮换）｜`docs/FIXTURES.md`（夹具与真实取数）｜
`docs/ARCHITECTURE.md`（架构与数据流）｜`docs/ACCEPTANCE.md`（T9 23 项验收矩阵与证据）｜`docs/notes/T0.md … T9.md`（各任务交接记录）。

---

## 2. 环境要求与安装（uv 依赖管理）

- **Python 3.12**（`pyproject.toml` 要求 `>=3.11`；本项目在 Python 3.12 上验证）。
- **依赖管理统一采用 uv**（WSL 已安装 `uv`，本机验证版本 0.12.17）：
  - 依赖声明在 `pyproject.toml`（`dependencies` + `dependency-groups.dev`）；
  - 解析结果锁定在仓库根的 `uv.lock`（已提交入库，保证任意机器可复现）；
  - `uv sync --frozen` 按锁文件准备仓库内 `.venv/` 并安装运行 + 开发依赖。
- ⚠️ **本机环境说明**：系统 Python 没有 `pip` / `ensurepip`（也无写权限），**不要往系统 Python 装包**；项目依赖一律装在 `.venv/`。
  `main.py`、`ria.contracts`、`ria.calc`、`ria.agent` 等纯标准库路径也可直接用 `python3` 跑。
- 前端构建与 Playwright E2E 需要 Node 20+ 与 npm（仅构建/测试期；运行期由 FastAPI 直接托管 `frontend/dist`，不需要 Node）。数据库用标准库 SQLite。

### 标准方式：uv（推荐，本机已验证）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI
uv sync --frozen          # 按 uv.lock 创建 .venv，并安装运行依赖 + dev 组（pytest / pytest-cov）
```

之后用 `uv run` 执行命令（自动使用项目 `.venv`，无需手动激活）：

```bash
uv run python -m pytest -q
uv run python scripts/demo.py --no-report
LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none uv run python app.py
```

> 等价写法：直接调用 `.venv/bin/python ...`（`uv sync` 生成的虚拟环境）；本文档与 `scripts/smoke.sh` 中的 `.venv/bin/python`
> 命令在 `uv sync --frozen` 之后均可直接运行。
> 修改依赖时：编辑 `pyproject.toml` → `uv lock` → `uv sync`，并同步更新 `requirements*.txt` 的固定版本镜像。

### 备选 A：不生成/不使用 lock 的等价安装（`uv pip`，离线/指定解释器）

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

### 备选 B：有 pip 的非 uv 环境（`requirements*.txt` 是同一份依赖的固定版本镜像）

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

依赖清单（`pyproject.toml` / `uv.lock` / `requirements.txt` / `requirements-dev.txt` 保持一致，固定版本）：
`fastapi==0.170.10`、`uvicorn[standard]==0.41.0`、`pydantic==2.14.4`、`requests==2.34.2`、`python-dotenv==1.2.5`、`PyYAML==6.0.5`；
开发依赖：`pytest==9.2.0`、`pytest-cov==7.1.0`、`httpx==0.29.0`。旧 Streamlit / pandas / plotly 已于 W3（F10）彻底移除。

> 无需安装任何新依赖即可完成离线演示与全部测试；真实 MCP / LLM 才需要 `requests`（已装）与对应凭证（见下）。

---

## 3. 环境变量（`.env.example`，不写真实值）

复制样例并按需填写本地 `.env`（`.env` 已被 `.gitignore` 忽略，**绝不入库**）：

```bash
cp .env.example .env
```

代码实际读取的全部变量（共 18 个；以 `ria/**`、`scripts/**`、`amap_service.py` 中的 `os.getenv` / `os.environ` 为准）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `LOCATION_PROVIDER` | `mock` | 位置数据来源：`mock`（内置示例数据，离线）/ `mcp`（真实云睿 MCP） |
| `RIA_LLM_PROVIDER` | `none` | 自然语言抽取：`none`（规则抽取，离线）/ `openai_compatible`（LLM 增强） |
| `AMAP_MCP_URL` | 空 | 云睿 MCP 端点（仅真实模式，敏感） |
| `AMAP_MCP_TOKEN` | 空 | 云睿 MCP Bearer 令牌（仅真实模式，敏感） |
| `AMAP_API_KEY` | 空 | 高德 REST API Key（地址解析 / 周边 POI 兜底，可选，敏感） |
| `LLM_API_KEY` | 空 | OpenAI-compatible LLM API Key（可选，敏感；只做槽位建议，不参与计算） |
| `LLM_BASE_URL` | 空 | LLM 接口基址（可选） |
| `LLM_MODEL` | 空 | LLM 模型名（可选） |
| `RIA_DB_PATH` | `data/ria.db` | 方案库 SQLite 路径（`data/` 已 gitignore） |
| `RIA_DATA_MONTH` | `202609` | 位置数据统计月份（`YYYYMM`） |
| `RIA_LOCATION_CACHE` | `1` | `0` 关闭位置缓存包装（缓存命中不消耗 MCP 积分） |
| `RIA_LOCATION_CACHE_PATH` | `data/location_cache.json` | 位置缓存 JSON 路径（测试经 `tests/conftest.py` 指向临时目录，不写 `data/`） |
| `RIA_LOCATION_CACHE_TTL_HOURS` | `720` | 缓存有效期（小时，默认 30 天） |
| `RIA_LOCATION_MAX_CALLS` | `60` | 单次运行最大真实 MCP 调用次数 |
| `RIA_LOCATION_MAX_CREDITS` | `3000` | 最大积分额度（赛题额度 3000） |
| `RIA_LOCATION_CREDIT_ESTIMATE` | `2.5` | 返回无 `chargeCnt` 时的单次积分估算 |
| `RIA_LOCATION_REACH_MODES` | `walk` | 可达圈模式（`walk,bike,drive` 会增加真实调用） |
| `RIA_REAL_MCP` | 未设置（空） | 真实 MCP 联网开关（**仅进程环境变量生效，不从 `.env` 自动加载**）：`0/false/no/off` → 硬关闭真实调用（中文报错提示切回 mock，`scripts/smoke.sh` 默认导出 `=0`）；`1` → 允许真实调用，也是 `mcp_probe` / `record_fixtures` 的联网门禁；未设置时真实模式按凭证正常调用（pytest 环境下默认禁止真实联网，除非显式 `=1` 或注入离线 transport） |

完整说明与安全要求见 `.env.example` 与 `docs/SECURITY.md`。**不填任何凭证也能跑通全部离线功能。**

---

## 4. 快速开始

### 4.1 离线 mock 模式（默认，一条命令启动独立 Web 前端 + FastAPI）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI
uv sync --frozen
# 构建独立前端（React + TypeScript + Vite → frontend/dist，由 FastAPI StaticFiles 托管）
cd frontend && npm ci && npm run build && cd ..
# 单命令启动 FastAPI + Uvicorn + 静态 SPA（默认 http://127.0.0.1:8000；可用 RIA_HOST / RIA_PORT 覆盖）
LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none uv run python app.py
```

浏览器打开 <http://127.0.0.1:8000>（健康检查 `GET /api/v1/health`；API 文档 `/docs`）。
开发期可双终端热更新：终端 1 `uv run uvicorn ria.api.app:app --reload --port 8000`；终端 2 `cd frontend && npm run dev`（Vite `:5173` 代理 `/api` 到 `:8000`）。
界面为中文 5 视图（顶部 5 步药丸导航）：**01 对话开户 / 02 点位与位置数据 / 03 测算与方案对比 / 04 报告 / 05 版本历史**；顶部与页脚固定显示
「示例数据（mock，非实时）」「指数不是人数 / 月均非实时」「不构成投资建议」。

- **无 LLM key**：`RIA_LLM_PROVIDER=none`（默认）→ 使用「**规则抽取模式**」，不访问任何 LLM 接口；界面显示当前抽取模式。
- **mock 位置数据**：页面显示「**示例数据（mock）**」徽标与统计月份（默认 `202609`）；日型/小时指数为相对指数、非人数、非实时。
- **成本参数来源（`defaults_used`）**：界面初始成本参数为**示例默认值**（`defaults_used=True`）；在「测算与方案对比」勾选
  「我已按实际加盟 / 租金 / 装修 / 人工报价核对成本参数」后转为**用户已核对**（`defaults_used=False`）。未核对时：
  成本明细来源标为「参数表单值（初始为示例默认值，需按实际核实）」、风险清单出现 `COST_DEFAULTS_USED`、报告附「参数来源声明」。
- **客单价 / 日客流口径**：界面默认 `daily_customers = average_order_value = 0`（不把示例数字冒充用户锚点），由位置营收区间
  （T3 品类基准 × 消费画像 / 参考店校准）提供；无快照且未手工填写时会给中文校验提示（先查点位快照或手工填日客流/客单价）。

### 4.2 纯命令行离线演示（命令行路径）

```bash
uv run python scripts/demo.py                      # 或：.venv/bin/python scripts/demo.py
# 可选：--db data/demo.db --report data/demo.md --month 202609 --no-report
```

输出 12 步：对话确认（商场店）→ 位置/营收/规则/测算/风险 → 对话确认（社区店，含 AI 推断待确认 → 用户确认）→
位置/营收/规则/测算/风险 → 参考店校准示例（同尺度示例参考店）→ 方案保存/对比/回退/确认后应用 →
中文报告摘要 → 完成说明。默认把演示库写到 `data/demo_<时间戳>.db`、报告写到 `data/demo_report_<时间戳>.md`（不污染 `data/ria.db`）。
命令行与界面的客单价口径一致（均走 T3 品类基准）；CLI 的成本参数同样标记 `defaults_used=True`（示例默认值）。
逐步脚本与预期数字见 `docs/DEMO.md`。

### 4.3 切换真实 MCP（可选）

1. 在本地 `.env` 填写 `AMAP_MCP_URL` / `AMAP_MCP_TOKEN`（可选 `AMAP_API_KEY`）；确认 `.env` 未被跟踪（`git check-ignore -v .env`）。
2. 先做只读检查（不消耗积分，`initialize + tools/list` ≤5 次请求；未设 `RIA_REAL_MCP=1` 会直接拒绝联网）：

   ```bash
   RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe
   ```

3. 切换运行模式：`LOCATION_PROVIDER=mcp uv run python app.py`（或其它服务调用里设 `LOCATION_PROVIDER=mcp`）。
   页面/报告会显示「实时 MCP · 统计月份」；若凭证缺失/失效/额度用尽，或进程环境设置了 `RIA_REAL_MCP=0`（硬关闭），
   会给出中文 `RiaUnavailableError` 提示，可随时切回 `LOCATION_PROVIDER=mock`。
4. 受控取数写夹具（默认拒绝联网，先 `--dry-run`）：见 `docs/FIXTURES.md` 第 4 节。
   真实调用受缓存与额度保护（默认 `RIA_LOCATION_MAX_CALLS=60`、`RIA_LOCATION_MAX_CREDITS=3000`、TTL 720 小时）。

---

## 5. 演示与测试命令

> 先执行 `uv sync --frozen`。下表中 `uv run python …` 与 `.venv/bin/python …` 等价（`uv run` 自动使用项目 `.venv`）。

| 目的 | 命令 | 期望（2026-12-29 最终实测） |
|---|---|---|
| 一键离线冒烟 | `bash scripts/smoke.sh` | **6/6 PASS**，退出码 0（环境 → 全量 pytest → `main.py` 基线 → `demo.py --no-report` → 前端构建 + FastAPI/SPA + Playwright 无头冒烟 → 密钥扫描） |
| 全量测试（离线） | `uv run python -m pytest -q` | 全量 pytest 全绿（unit / api / ui 纯函数 / integration / e2e / acceptance） |
| 前端类型与单测 | `cd frontend && npm run typecheck && npm run test` | Vitest（UI 组件 / 11 个 SVG 图表 / 5 个业务视图）全绿 |
| 前端生产构建 | `cd frontend && npm run build` | 输出 `frontend/dist/`；首屏 JS gzip < 200KB（约 166KB） |
| 浏览器 E2E + 视觉/动效门禁 | `cd frontend && npx playwright test` | Playwright 全绿：full-flow / p0-p1-p2 / errors / visual-motion-gates（1440×900 与 390×844、reduced-motion、0 溢出、0 console error、0 外网请求） |
| 覆盖率 | `.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing` | 目标：calc / revenue / plans ≥85%，agent / report ≥80%，P1/P2 新核心模块 ≥90%；当前 **TOTAL 89%**（P2：`ranking.py` 95% · `calibration_feedback.py` 96% · `lifecycle.py` 91%；P1：`channels.py` 99% · `field_audit.py` 99% · `montecarlo.py` 97% · `cashflow.py` 92%；`model.py` 90% · `risks.py` 88% · `builder.py` 87%；明细见 `docs/ACCEPTANCE.md` §11） |
| 旧 API 基线 | `.venv/bin/python -m pytest tests/unit/test_calc_legacy.py -q` | 19 passed（305000 / 81000 / 63850 / 17150 / 17.7842566 等） |
| 旧命令行基线 | `python3 main.py` | 退出码 0；数值与改造前一致（含三情景、保本 101.14→102、预算超支 5000、ROI 5.62%/67.48%） |
| 离线完整演示 | `.venv/bin/python scripts/demo.py`（或加 `--no-report`） | 退出码 0；12 步输出（含 P2 多点位排序/合同生命周期/投后实绩闭环）；报告标题「奶茶 开店投资分析报告」，含 `COST_DEFAULTS_USED` 与参数来源声明 |
| API 测试 | `uv run python -m pytest tests/api -q` | 覆盖 `/api/v1/*` 全部端点、确认门禁 409、重复实绩 409、503 切回 mock、报告中文文件名 |
| 集成 / E2E / 验收 | `uv run python -m pytest tests/integration tests/e2e tests/acceptance -q` | 全绿（HTTP E2E + 验收矩阵 + 依赖/文档自检） |
| 真实 MCP 冒烟（默认跳过） | `RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe` | 显式开关才联网；≤5 次只读请求；不打印凭证 |
| 23 项验收证据 | 见 `docs/ACCEPTANCE.md` | 清单 7、8、10–30 全部 **PASS**（无 N/A）；7 项基线（1–6、9）回归通过 |

更详细的测试分层、关键基线与复现步骤见 `docs/TESTING.md`。

---

## 6. 常见问题（FAQ）

**Q1：运行 `python3 -m pytest` 或 `pip install` 报「no module named pip / ensurepip is not available」？**
本机系统 Python 无 pip/ensurepip，依赖管理统一用 uv。先 `uv sync --frozen`（按 `uv.lock` 准备 `.venv`），再用 `uv run` 或 `.venv`：

```bash
uv sync --frozen
uv run python -m pytest -q
uv run python scripts/demo.py
bash scripts/smoke.sh
```

不要往系统 Python 装包；网络受限时 `.venv` 已装好全部依赖，离线可用。

**Q2：没有云睿 MCP / 高德 / LLM 凭证能演示吗？**
能，而且**默认就是离线**：`LOCATION_PROVIDER=mock`（内置示例点位）与 `RIA_LLM_PROVIDER=none`（规则抽取）。
界面/报告会明确标注「示例数据（mock）」；位置指数只用于相对热度与校准，不会当人数用。需要真实数据时再按第 4.3 节配置 `.env` 切换。

**Q3：报告/页面里的位置数据是真实的吗？为什么写着「示例数据（mock）」？**
默认数据来自 `ria/location/fixtures/*.json`（由《云睿 MCP 核心能力介绍》HTML 内的 verified-data 与 2026-12-29 只读探测节选重建，
其余字段为示例推算），**不是实时、不是当前真实门店数据**。每份快照/报告都带 mock 徽标与「指数不是人数、非实时」提示；
来源明细见 `docs/FIXTURES.md`。

**Q4：为什么默认「未校准」？和参考店校准有什么区别？**
没有参考店或同口径锚点时，模型无法把「相对指数」换算成「人数」，因此默认 `uncalibrated`：**相对热度因子 = 1.0 + 明确警告**，
日客流只由品类基准（示例配置）× 竞争修正 × 可达修正得到。提供**同口径同尺度**的参考店（日客流 + 日均客流指数；客单价可选）
或显式锚点后，才会按比例校准（`calibration=reference_store` / `category_benchmark`）。注意不要把 T0 小尺度样例的参考店指数
套到 mock 快照（10^5~10^6）上，否则会放大客流；示例见 `docs/DEMO.md` 第 3.3 节。

**Q5：会消耗 MCP 积分/费用吗？额度怎么保护？**
默认 mock 不联网、不消耗积分。只有显式 `LOCATION_PROVIDER=mcp` 或 `RIA_REAL_MCP=1` 的手工脚本才调用真实 MCP（赛题额度 3000 积分）；
调用前有缓存（默认 30 天 TTL，命中不扣积分）与额度保护（默认最多 60 次/3000 积分，超出中文报错并提示切回 mock）；
`mcp_probe` 单次运行上限 5 次请求，`record_fixtures.py` 默认上限 12 次调用。验收/演示环境可设 `RIA_REAL_MCP=0` 硬关闭真实调用。
观测计费：围栏常驻分析约 2.5 积分、点位数量约 0.5 积分。

**Q6：为什么商场店在示例里「不可回本」？**
默认未校准 + mock 示例成本（商场店 60㎡：月租金 12,000、5 名员工、初始投入 347,000）下，示例营收中值 45,682 元/月低于保本营收
69,385 元/月，因此模型如实给出负净利与 `PAYBACK_UNRECOVERABLE` 等高风险提示——这是示例假设的结果，不是对真实商场的判断；
可修改面积/租金/人工/预算或提供参考店校准后重算（见 `docs/DEMO.md` 对比与 `docs/MODEL.md` 口径）。

**Q7：token/Key 泄露了怎么办？**
按 `docs/SECURITY.md` 第 5 节：立即在云睿/高德/LLM 控制台**吊销旧凭证并新建** → 只更新本地 `.env` → 检查 `git log` 历史与日志/报告/夹具 →
核对积分消耗（`data/location_cache.json` 的 `quota` 或控制台用量）→ 记录事故但不写凭证值 → 用第 4 节的密钥扫描方法复核。
`AMAP_MCP_TOKEN` 与 `AMAP_MCP_URL` 只存在于本地 `.env`（已忽略）；代码、夹具、日志、报告、异常信息均不打印凭证（T2 已实现脱敏）。

**Q8：Web 页面打不开或命令报错？**
先确认已构建前端 `cd frontend && npm ci && npm run build`，再用 `uv run python app.py` 启动 FastAPI + Uvicorn（默认 `127.0.0.1:8000`；端口占用可设 `RIA_PORT=8001`）；
开发期可用 `uv run uvicorn ria.api.app:app --reload` + `cd frontend && npm run dev`。本机若有 `HTTP(S)_PROXY`，健康检查请用 `curl --noproxy '*' http://127.0.0.1:8000/api/v1/health`。
若页面提示参数校验失败（如未接位置营收且日客流/客单价为 0），请先在「点位与位置数据」查询点位快照，或在「月度经营」手工填写日客流/客单价；
也可用 `scripts/demo.py` 在命令行复现全流程。

**Q9：报告里为什么出现 `COST_DEFAULTS_USED` 风险？怎么去掉？**
说明成本与经营参数当前是表单初始的**示例默认值**（未按实际合同/报价核对）。在界面「测算与方案对比」勾选
「我已按实际加盟 / 租金 / 装修 / 人工报价核对成本参数」后重新测算/保存（`defaults_used=False`），该风险与「参数来源声明」即消失，
成本明细来源转为用户输入口径。

---

## 7. 当前交付状态（P2 收尾，供评审知悉）

- **全部工作包已交付**：
  - **T0**：冻结契约 `ria/contracts.py`、仓库基线与公共样例；
  - **T1–T6**：计算引擎、位置数据层、营收模型与场景模板、对话抽取与确认门禁、方案库/对比/版本、画像规则/风险/报告；
  - **F0–F11（前端换栈重写）**：退役 Streamlit/pandas/plotly，改为 React 19 + TypeScript 5 + Vite 6 独立 SPA + FastAPI/Uvicorn REST API；保留纯 Python 编排 `ria/ui/flows.py` 与 `ria/ui/display.py`；5 视图、11 个自研 SVG 图表、Playwright E2E 与 SKILL.md §9 视觉/动效/无障碍门禁；
  - **T8**：文档（README / MODEL / DEMO / TESTING / SECURITY / FIXTURES / ARCHITECTURE）、`scripts/demo.py` 离线演示、依赖与环境/安全基线；
  - **T9**：`tests/integration`、`tests/e2e`、`tests/acceptance`、`scripts/smoke.sh`、`docs/ACCEPTANCE.md`；
  - **P0 / P1 / P2 决策链路升级**（`docs/plans/P0/P1/P2_*`、`docs/notes/P0/P1/P2.md`）：相对校准/位置特征/三层门禁/逆向底线/招商核验 → 双渠道/产能/淡旺季/蒙特卡洛/实地踩点 → **多候选点位排序与帕累托 + 租约/加盟合同生命周期 NPV/IRR + 投后实绩四维归因/经验贝叶斯/参考店回流**。
- **验收结论**：`docs/ACCEPTANCE.md` 23 项未完成清单（7、8、10–30）**全部 PASS**、无 N/A（清单 16 的真实 MCP 在线冒烟为可选、本轮不执行，W1 已完成 5 次只读探测并记录于 `docs/notes/T2.md`）；7 项基线（1–6、9）回归通过。
- **最终实测**：`uv run python -m pytest -q` 全量全绿；`cd frontend && npm run typecheck && npm run test && npm run build` 全绿（首屏 JS gzip 约 166KB）；`cd frontend && npx playwright test` 全绿；`bash scripts/smoke.sh` → **6/6 PASS**；`python3 main.py` 基线 0 漂移；`scripts/demo.py` 退出码 0；`GET /api/v1/health` 与 `GET /` 均 200。
- **已修复缺陷/需求（W1–W3，记录于各 `docs/notes/T*.md`）**：
  D1（T3 锚点尺度 → 默认未校准、相对热度 1.0 + 警告）、D2（T4 自然表达）、D3（T1/T3：`compute` 在提供有效 `revenue_inputs` 时允许 `params.average_order_value == 0`，
  `validate_params(..., allow_zero_order_value=...)` 同步支持；界面/CLI 默认 0/0 走品类基准）、D4/D5（D5：报告标题在品牌为占位词「待定」时回退品类/「餐饮项目」）、
  D6（T6：含方案对比的报告对比表文本统一软化，禁用词 0 命中）、R3（成本参数示例默认值来源标注 + `COST_DEFAULTS_USED` + 报告参数来源声明 + 界面核对勾选）、
  R4（界面画像规则表含 `budget_over`，与报告一致）。
- **残余观察项**：真实 MCP / 真实 LLM 在线冒烟为可选、默认不执行（默认 mock + 规则抽取 0 外网请求）；真实浏览器下载、响应式与 reduced-motion 已由 Playwright 门禁覆盖；
  历史文档（`docs/notes/T0.md`、`T2.md` 与 `项目完成度评估.md` 的早期记录）中仍提到已删除的根目录遗留脚本 `test_amap.py`（W3 已删除，原因见 `docs/notes/T8.md` 第 11 节）。
- 安全与合规基线见 `docs/SECURITY.md`；数据来源与 mock 声明见 `docs/FIXTURES.md`；口径与公式见 `docs/MODEL.md`；验收证据见 `docs/ACCEPTANCE.md`。


---

## 8. 前端换栈与验证入口（F0–F11）

- **独立前端**：`frontend/`（React 19 + TypeScript 5 + Vite 6 + Vitest + Playwright），冻结 Design Tokens 位于 `frontend/src/styles/tokens.css`；视觉基准原型保留在 `frontend/prototype/index.html`。
- **Python API**：`ria/api/`（FastAPI + Uvicorn + Pydantic v2），统一复用 `ria/ui/flows.py` / `ria/ui/display.py` 与领域服务；错误体统一为 `{error:{code,message,hint,field}}`；`app.py` 为唯一启动入口并由 FastAPI `StaticFiles` / SPA fallback 托管 `frontend/dist`。
- **构建产物与性能**：`cd frontend && npm run build` 生成单页产物，首屏 JS gzip 约 166KB（< 200KB 预算），无 CDN / 无外链字体 / 0 外网请求。
- **E2E 与视觉门禁**：`cd frontend && npx playwright test` 运行 full-flow、p0-p1-p2、errors、visual-motion-gates（桌面 1440×900 与移动 390×844、0 横向溢出、0 console error、`prefers-reduced-motion` 全部可见、全键盘可达）。
- **一键冒烟**：`bash scripts/smoke.sh`（6 步，含前端构建校验、真实 FastAPI+SPA 探测与 Playwright 无头核心冒烟）。
- **接口与交接**：各任务细节见 `docs/notes/F0.md` … `docs/notes/F11.md`，验收记录见 `docs/ACCEPTANCE.md`。
