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
| 位置 → 经营假设 | 参考店校准 / 显式锚点 / 未校准（默认，因子=1 + 警告）；竞争/可达修正；客单价消费画像有限调整；日客流/客单价/月营收低中高区间 | `ria/revenue/`（`estimate`） |
| 场景模板 | 商场店 / 社区店两套可编辑模板（面积/租金/人工/装修/加盟费/设备/竞争/营业时段/外卖占比等，逐项带来源） | `config/scenarios.yaml`、`ria/scenarios/`（`build_plan_draft`） |
| 确定性测算 | 初始投入明细与合计、月 P&L（固定+变动成本）、折旧摊销、爬坡期、静态回本 vs 累计现金流回本、ROI、完整口径保本、三情景、自适应多因素敏感性与龙卷风、预算评估、参数校验（中文错误） | `ria/calc/`（`compute`）、`investment_calculator.py` |
| 画像规则 + 风险 + 建议 | 预算/经验/在店程度/风险偏好规则（before → after + 理由）；15 个风险码（严重级/证据/建议）；条件式建议、最坏现金需求、最值得先核实的三件事；禁用绝对化承诺词 | `config/profile_rules.yaml`、`ria/report/`（`apply_profile_rules / evaluate_risks`） |
| 多方案对比 | 同方案多版本 / 跨方案对比：初始投入、月营收区间、月净利区间、回本、保本、关键风险、与基准差值、差异小结 | `ria/plans/compare.py`、`PlanService.compare` |
| 版本保存 / 回退 / 确认后应用 | SQLite 方案库（plans / versions / confirmations）；版本号自增；回退=复制成新版本（不改写历史）；`apply_version` 仅接受已确认版本并写审计 | `ria/plans/`（`PlanService`） |
| 中文报告 | 12 章节 Markdown（执行摘要、关键指标、位置依据、成本拆分、回本与保本、三情景、敏感性、画像适配、方案对比、风险与核实清单、来源/假设附录、免责声明）；每个数字带 `[S#]` 来源编号 | `ria/report/builder.py`（`build_report / to_markdown`） |
| 中文界面（5 视图） | 对话开户 / 点位与位置数据 / 测算与方案对比 / 报告 / 版本历史（Streamlit，只调服务层、不写公式） | `app.py`、`ria/ui/`（**T7 交付中**，见第 7 节状态说明） |
| 离线演示与基线 | `scripts/demo.py` 纯命令行全流程；`python3 main.py` 旧基线数值不变 | `scripts/demo.py`、`main.py` |

**目录结构概览**

```text
Restaurant_Investment_AI/
├── app.py                     # Streamlit 入口（T7 中文 5 视图）
├── main.py                    # 旧命令行基线示例（输出数值与改造前一致）
├── investment_calculator.py   # 旧 API 兼容壳（委托 ria.calc）
├── amap_service.py            # 高德 REST 兜底（地理编码 / 分页周边 POI）
├── ria/
│   ├── contracts.py           # 冻结的跨模块数据契约（只读）
│   ├── calc/                  # T1 确定性财务引擎
│   ├── location/              # T2 位置数据层（MCP 客户端 / mock / 缓存 / 夹具）
│   ├── revenue/               # T3 位置 → 经营假设模型
│   ├── scenarios/             # T3 商场店 / 社区店模板
│   ├── agent/                 # T4 中文对话状态机与槽位抽取（规则 + 可选 LLM）
│   ├── plans/                 # T5 SQLite 方案库 / 对比 / 回退 / 应用
│   ├── report/                # T6 画像规则 / 风险 / 建议 / 中文报告
│   └── ui/                    # T7 界面组件
├── config/
│   ├── cost_defaults.yaml     # 成本项参考区间与默认值（示例，需核实）
│   ├── scenarios.yaml         # 商场店 / 社区店模板（模型假设）
│   ├── profile_rules.yaml     # 画像规则与风险阈值
│   └── location_codes.yaml    # 餐饮/购物分类代码子集与别名
├── scripts/
│   ├── demo.py                # 离线全流程演示（本仓库自带）
│   ├── record_fixtures.py     # 可选：真实 MCP 取数写夹具（默认拒绝联网）
│   └── smoke.sh               # 一键冒烟脚本（T9 交付）
├── tests/                     # unit/（已交付）+ ui/ integration/ e2e/ acceptance/（T7/T9）
├── docs/                      # MODEL / DEMO / TESTING / SECURITY / FIXTURES / ARCHITECTURE + notes/T0–T9
├── data/                      # 运行数据（SQLite / 缓存 / 演示输出）——已 gitignore
├── requirements.txt / requirements-dev.txt
├── .env.example / .gitignore
└── pyproject.toml             # pytest / coverage 配置
```

**文档索引**：`docs/MODEL.md`（公式/口径/规则表/默认值/局限）｜`docs/DEMO.md`（商场店 vs 社区店演示脚本）｜
`docs/TESTING.md`（测试分层/命令/基线/覆盖率）｜`docs/SECURITY.md`（凭证/脱敏/轮换）｜`docs/FIXTURES.md`（夹具与真实取数）｜
`docs/ARCHITECTURE.md`（架构与数据流）｜`docs/notes/T0.md …`（各任务交接记录）。

---

## 2. 环境要求与安装

- **Python 3.12**（`pyproject.toml` 要求 `>=3.10`；本项目在 Python 3.12 上验证）。
- ⚠️ **本机环境说明**：系统 Python 没有 `pip` / `ensurepip`（也无写权限），因此**项目依赖装在仓库内的 `.venv/`**。
  所有需要第三方依赖的命令请用 `.venv/bin/python`；`main.py`、`ria.contracts`、`ria.calc`、`ria.agent`
  等纯标准库路径也可直接用 `python3` 跑。
- 不需要 Node、数据库服务或任何系统级依赖；SQLite 用标准库。

### 方式 A：本机已验证（`uv`，位于 `~/.local/bin/uv`）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

### 方式 B：有 pip 的环境

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

依赖清单（与 `.venv` 实际安装版本一致，固定版本，见 `requirements.txt` / `requirements-dev.txt`）：
`streamlit==1.69.0`、`pandas==3.1.2`、`plotly==7.3.0`、`requests==2.34.2`、`python-dotenv==1.2.5`、`PyYAML==6.0.5`；
开发依赖：`pytest==9.2.0`、`pytest-cov==7.1.0`。

> 无需安装任何新依赖即可完成离线演示与全部测试；真实 MCP / LLM 才需要 `requests`（已装）与对应凭证（见下）。

---

## 3. 环境变量（`.env.example`，不写真实值）

复制样例并按需填写本地 `.env`（`.env` 已被 `.gitignore` 忽略，**绝不入库**）：

```bash
cp .env.example .env
```

| 变量 | 默认 | 说明 |
|---|---|---|
| `LOCATION_PROVIDER` | `mock` | 位置数据来源：`mock`（内置示例数据，离线）/ `mcp`（真实云睿 MCP） |
| `RIA_LLM_PROVIDER` | `none` | 自然语言抽取：`none`（规则抽取，离线）/ `openai_compatible`（LLM 增强） |
| `AMAP_MCP_URL` | 空 | 云睿 MCP 端点（仅真实模式，敏感） |
| `AMAP_MCP_TOKEN` | 空 | 云睿 MCP Bearer 令牌（仅真实模式，敏感） |
| `AMAP_API_KEY` | 空 | 高德 REST API Key（地址解析/周边 POI 兜底，可选，敏感） |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 空 | OpenAI-compatible LLM 配置（可选；只做槽位建议，不参与计算） |
| `RIA_DB_PATH` | `data/ria.db` | 方案库 SQLite 路径 |
| `RIA_DATA_MONTH` | `202609` | 位置数据统计月份（`YYYYMM`） |
| `RIA_LOCATION_CACHE` / `RIA_LOCATION_CACHE_PATH` / `RIA_LOCATION_CACHE_TTL_HOURS` | `1` / `data/location_cache.json` / `720` | 位置缓存开关、路径、TTL |
| `RIA_LOCATION_MAX_CALLS` / `RIA_LOCATION_MAX_CREDITS` / `RIA_LOCATION_CREDIT_ESTIMATE` | `60` / `3000` / `2.5` | 真实调用次数/积分上限与估算 |
| `RIA_LOCATION_REACH_MODES` | `walk` | 可达圈模式（`walk,bike,drive` 会增加真实调用） |
| `RIA_REAL_MCP` | 未设置 | **仅手工脚本**（`mcp_probe` / `record_fixtures`）的真实取数开关，必须显式 `=1` |

完整说明与安全要求见 `.env.example` 与 `docs/SECURITY.md`。**不填任何凭证也能跑通全部离线功能。**

---

## 4. 快速开始

### 4.1 离线 mock 模式（默认，一条命令启动界面）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI
LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none .venv/bin/python -m streamlit run app.py
```

浏览器打开提示的地址（默认 <http://localhost:8501>）。无头环境可加 `--server.headless true --server.port 8599`。

- **无 LLM key**：`RIA_LLM_PROVIDER=none`（默认）→ 使用「**规则抽取模式**」，不访问任何 LLM 接口；界面/回复提示当前为规则抽取。
- **mock 位置数据**：页面顶部显示「**示例数据（mock）**」徽标与统计月份（默认 `202609`）；日型/小时指数为相对指数、非人数、非实时。

### 4.2 纯命令行离线演示（不依赖 Streamlit）

```bash
.venv/bin/python scripts/demo.py
# 可选：--db data/demo.db --report data/demo.md --month 202609 --no-report
```

输出 8 步：对话确认（商场店）→ 位置/营收/规则/测算/风险 → 对话确认（社区店，含 AI 推断待确认 → 用户确认）→
位置/营收/规则/测算/风险 → 参考店校准示例（同尺度示例参考店）→ 方案保存/对比/回退/确认后应用 →
中文报告摘要 → 完成说明。默认把演示库写到 `data/demo_<时间戳>.db`、报告写到 `data/demo_report_<时间戳>.md`（不污染 `data/ria.db`）。
逐步脚本与预期数字见 `docs/DEMO.md`。

### 4.3 切换真实 MCP（可选）

1. 在本地 `.env` 填写 `AMAP_MCP_URL` / `AMAP_MCP_TOKEN`（可选 `AMAP_API_KEY`）；确认 `.env` 未被跟踪（`git check-ignore -v .env`）。
2. 先做只读检查（不消耗积分，`initialize + tools/list` ≤5 次请求）：

   ```bash
   RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe
   ```

3. 切换运行模式：`LOCATION_PROVIDER=mcp .venv/bin/python -m streamlit run app.py`（或在 `scripts/demo.py` 之外的服务调用里设置 `LOCATION_PROVIDER=mcp`）。
   页面/报告会显示「实时 MCP · 统计月份」；若凭证缺失/失效/额度用尽，会给出中文 `RiaUnavailableError` 提示，可随时切回 `LOCATION_PROVIDER=mock`。
4. 受控取数写夹具（默认拒绝联网，先 `--dry-run`）：见 `docs/FIXTURES.md` 第 4 节。
   真实调用受缓存与额度保护（默认 `RIA_LOCATION_MAX_CALLS=60`、`RIA_LOCATION_MAX_CREDITS=3000`、TTL 720 小时）。

---

## 5. 演示与测试命令

| 目的 | 命令 | 期望 |
|---|---|---|
| 全量测试（离线） | `.venv/bin/python -m pytest -q` | 全部通过（当前 **720 passed**；T7/T9 新增用例后以实测为准） |
| 覆盖率 | `.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing` | 目标：calc/revenue/plans ≥85%，agent/report ≥80%（当前合计约 87%） |
| 旧 API 基线 | `.venv/bin/python -m pytest tests/unit/test_calc_legacy.py -q` | 19 passed（305000 / 81000 / 63850 / 17150 / 17.7842566 等） |
| 旧命令行基线 | `python3 main.py` | 退出码 0；数值与改造前一致（含三情景、保本 101.14→102、预算超支 5000、ROI 5.62%/67.48%） |
| 离线完整演示 | `.venv/bin/python scripts/demo.py` | 退出码 0；8 步输出 + 报告 Markdown |
| 冒烟脚本 | `bash scripts/smoke.sh` | **T9 将交付**（暂未提供）；T9 会串起 pytest、`main.py`、`scripts/demo.py`、Streamlit 启动与密钥扫描 |
| UI 测试 | `.venv/bin/python -m pytest tests/ui -q` | **T7 将交付**（当前无 `tests/ui` 用例）；T7 用 `streamlit.testing.v1.AppTest` 覆盖 mock 全流程 |
| 真实 MCP 冒烟（默认跳过） | `RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe` | 显式开关才联网；≤5 次只读请求；不打印凭证 |

更详细的测试分层、关键基线与复现步骤见 `docs/TESTING.md`。

---

## 6. 常见问题（FAQ）

**Q1：运行 `python3 -m pytest` 或 `pip install` 报「no module named pip / ensurepip is not available」？**
本机系统 Python 无 pip/ensurepip。请用 `uv` 安装依赖到项目 `.venv`（第 2 节方式 A），或使用已创建好的 `.venv`：

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/demo.py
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
日客流只由品类基准（示例配置）× 竞争修正 × 可达修正得到。提供**同口径同尺度**的参考店（日客流 + 日均客流指数，可加客单价）
或显式锚点后，才会按比例校准（`calibration=reference_store` / `category_benchmark`）。注意不要把 T0 小尺度样例的参考店指数
套到 mock 快照（10^5~10^6）上，否则会放大客流；示例见 `docs/DEMO.md` 第 3.3 节。

**Q5：会消耗 MCP 积分/费用吗？额度怎么保护？**
默认 mock 不联网、不消耗积分。只有显式 `LOCATION_PROVIDER=mcp` 或 `RIA_REAL_MCP=1` 的手工脚本才调用真实 MCP（赛题额度 3000 积分）；
调用前有缓存（默认 30 天 TTL，命中不扣积分）与额度保护（默认最多 60 次/3000 积分，超出中文报错并提示切回 mock）；
`mcp_probe` 单次运行上限 5 次请求，`record_fixtures.py` 默认上限 12 次调用。观测计费：围栏常驻分析约 2.5 积分、点位数量约 0.5 积分。

**Q6：为什么商场店在示例里「不可回本」？**
默认未校准 + mock 示例成本（商场店 60㎡：月租金 12,000、5 名员工、初始投入 347,000）下，示例营收中值 45,682 元/月低于保本营收
69,385 元/月，因此模型如实给出负净利与 `PAYBACK_UNRECOVERABLE` 等高风险提示——这是示例假设的结果，不是对真实商场的判断；
可修改面积/租金/人工/预算或提供参考店校准后重算（见 `docs/DEMO.md` 对比与 `docs/MODEL.md` 口径）。

**Q7：token/Key 泄露了怎么办？**
按 `docs/SECURITY.md` 第 5 节：立即在云睿/高德/LLM 控制台**吊销旧凭证并新建** → 只更新本地 `.env` → 检查 `git log` 历史与日志/报告/夹具 →
核对积分消耗（`data/location_cache.json` 的 `quota` 或控制台用量）→ 记录事故但不写凭证值 → 用第 4 节的密钥扫描方法复核。
`AMAP_MCP_TOKEN` 与 `AMAP_MCP_URL` 只存在于本地 `.env`（已忽略）；代码、夹具、日志、报告、异常信息均不打印凭证（T2 已实现脱敏）。

**Q8：Streamlit 页面打不开或命令报错？**
确认用 `.venv/bin/python -m streamlit run app.py`（系统 Python 无依赖）；端口占用时加 `--server.port 8599`；
无头环境加 `--server.headless true`。若 `app.py`/`ria/ui` 正处于 T7 重写中，可先用 `scripts/demo.py` 完成离线全流程演示。

---

## 7. 当前交付状态（供评审/后续任务知悉）

- **已交付并验证（G1）**：T0 契约与基线；T1 计算引擎；T2 位置数据层（mock 默认 + 受控真实 MCP）；T3 营收模型与场景模板；
  T4 对话抽取与确认门禁；T5 方案库/对比/版本；T6 画像规则/风险/报告；T8 文档、离线演示与依赖/安全基线。
  当前全量测试 `720 passed`，`python3 main.py` 基线不变，`scripts/demo.py` 离线全流程通过。
- **并行中**：T7（`app.py`、`ria/ui/**`、`tests/ui/**`）重写中文 5 视图；T9（`tests/integration|e2e|acceptance`、
  `scripts/smoke.sh`、`docs/ACCEPTANCE.md`）做 23 项验收。
- **已知缺陷登记（`docs/notes/T8.md`）**：D3 = `ria/calc/engine.py::compute` 在应用 `revenue_inputs` 之前先校验
  `params.average_order_value > 0`，而 T3 `build_plan_draft().params` 的日客流/客单价为 0；`scripts/demo.py` 已用「先用营收中值预填」兜底，
  建议 T1/T3 后续对齐（详见 `docs/ARCHITECTURE.md` 第 9 节）。
- 安全与合规基线见 `docs/SECURITY.md`；数据来源与 mock 声明见 `docs/FIXTURES.md`；口径与公式见 `docs/MODEL.md`。
