# 测试说明（TESTING）

> 覆盖清单 **27（自动化测试）**、**25（测试说明）**、**26（可复现验证）**。
> 原则：**默认全离线**（`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_DATA_MONTH=202609`），
> 单元测试/集成/E2E 不访问真实 MCP、不调用 LLM、不连外网；所有落盘一律 `tmp_path`；
> 真实 MCP 冒烟只在显式 `RIA_REAL_MCP=1` 的独立脚本中执行（默认跳过，≤5 次只读请求）。

## 1. 环境与统一命令

本机系统 Python 无 `pip`/`ensurepip`，依赖装在项目 `.venv/`（Python 3.12）。所有命令在仓库根目录执行：

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI

# 全量测试（离线，默认）
.venv/bin/python -m pytest -q

# 指定模块 / 文件
.venv/bin/python -m pytest tests/unit/test_calc_*.py -q
.venv/bin/python -m pytest tests/unit/test_revenue_*.py tests/unit/test_scenarios.py -q
.venv/bin/python -m pytest tests/unit/test_agent_*.py -q
.venv/bin/python -m pytest tests/unit/test_plans_*.py -q
.venv/bin/python -m pytest tests/unit/test_report_*.py -q
.venv/bin/python -m pytest tests/unit/test_location_*.py -q

# 覆盖率（pyproject.toml 已配置 source=["ria"], branch=true）
.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing

# 旧 API 基线回归（0.4 节数值）
.venv/bin/python -m pytest tests/unit/test_calc_legacy.py -q
python3 main.py        # 纯标准库可跑

# 纯命令行离线演示（全流程）
.venv/bin/python scripts/demo.py
.venv/bin/python scripts/demo.py --db /tmp/ria_demo.db --report /tmp/ria_demo.md
```

- `pyproject.toml`：`testpaths=["tests"]`、`pythonpath=["."]`、`--import-mode=importlib`；
  `tests/conftest.py` 已 `setdefault` 离线环境变量（防止误连真实服务）。
- 系统 `python3` 可直接导入 `ria.contracts`、`ria.calc`、`ria.agent`、`main.py`（纯标准库路径）；
  涉及 PyYAML/Streamlit/requests 的路径用 `.venv/bin/python`。

## 2. 测试分层

| 层级 | 归属 | 位置 | 内容 | 联网 |
|---|---|---|---|---|
| 契约测试 | Lead（T0） | `tests/unit/test_contracts.py`（26） | 契约类型、常量、序列化往返、`RangeValue` 校验、`CostParams.from_dict` 严格整数、SiteSnapshot 访问器 | 否 |
| 模块单测 | T1–T6 | `tests/unit/test_*.py`（694） | 纯函数/规则/状态机/存储/Provider；正常+边界+错误（中文 `RiaValidationError` 断言） | 否 |
| 集成测试 | T9 | `tests/integration/**`（T9 交付；当前目录为空占位） | mock snapshot → revenue → calc → report → plans save/compare/rollback/apply 全链路；对话确认门禁 | 否 |
| UI 测试 | T7 | `tests/ui/**` + `ria/ui/**`（T7 交付；当前目录为空占位） | `streamlit.testing.v1.AppTest` 启动与 mock 全流程、中文关键文案、无未捕获异常 | 否 |
| 端到端 E2E | T9 | `tests/e2e/**`（T9 交付） | 对话→确认→两候选点→测算→对比→报告→版本 的端到端路径 | 否 |
| 验收矩阵 | T9 | `tests/acceptance/**`、`docs/ACCEPTANCE.md`（T9 交付） | 23 项未完成清单逐项 PASS/FAIL + 证据；7 项基线回归 | 否 |
| 真实 MCP 冒烟 | T2（可选） | `ria/location/mcp_probe.py`、`scripts/record_fixtures.py` | 显式 `RIA_REAL_MCP=1`、只读、≤5 次探测 / ≤12 次取数、记录积分 | 是（可选） |
| 冒烟脚本 | T9 | `scripts/smoke.sh`（T9 交付；当前未提供） | 一键跑 pytest + `main.py` + `scripts/demo.py` + 可选 `streamlit` 短时启动 + 密钥扫描 | 否（默认） |

**T8 说明**：T8 独占可写路径不含 `tests/**`（`tests/unit` 归 T1–T6/Lead，`tests/integration|e2e|acceptance|ui` 归 T7/T9），
因此 T8 未新增/修改测试文件；T8 的验证方式是「全量 pytest + `scripts/demo.py` + `python3 main.py` + 全新 venv 复现 + 密钥扫描」，
结果记录在 `docs/notes/T8.md`。

## 3. 当前模块单测清单（2026-12-29，合计 **720 passed**；T7 的 `tests/ui` 与 T9 的集成/E2E/验收用例另计）

| 模块（归属） | 文件（用例数） | 小计 |
|---|---|---:|
| 契约（Lead/T0） | `test_contracts.py`（26） | 26 |
| 计算引擎（T1） | `test_calc_engine.py`（35）、`test_calc_validation.py`（54）、`test_calc_defaults.py`（26）、`test_calc_legacy.py`（19）、`test_calc_sensitivity.py`（16） | 150 |
| 位置层（T2） | `test_location_provider.py`（28）、`test_location_validation.py`（52）、`test_location_cache.py`（20）、`test_location_mcp_client.py`（21）、`test_location_amap.py`（19）、`test_location_normalize.py`（16）、`test_location_registry.py`（13）、`test_location_codes.py`（11） | 180 |
| 营收模型 / 场景（T3） | `test_revenue_model.py`（19）、`test_revenue_calibration.py`（16）、`test_revenue_adjustments.py`（10）、`test_revenue_t2_fixtures.py`（5，D1 回归）、`test_scenarios.py`（22） | 72 |
| 对话抽取（T4） | `test_agent_extract.py`（149）、`test_agent_dialogue.py`（33）、`test_agent_llm.py`（19） | 201 |
| 方案库（T5） | `test_plans_service.py`（24）、`test_plans_compare.py`（7） | 31 |
| 报告 / 规则 / 风险（T6） | `test_report_builder.py`（22）、`test_report_risks.py`（20）、`test_report_rules.py`（18） | 60 |
| **合计** | 27 个测试文件 | **720** |

重点覆盖点（可直接对照各 `docs/notes/T#.md`）：
- **T1**：旧 API 基线逐项断言；新增成本项默认 0；折旧/爬坡/累计回本；负净利/0 客流；`revenue_inputs` 三档；
  校验中文错误（面积/客单价/员工数/比率/区间/档位/未知参数）；自适应档位（基准 150 与 500）；龙卷风排序与缺失 swing；预算评估。
- **T2**：Provider 协议与两站点快照差异；参数校验（月份/半径/WKT/代码/时段/画像标签/200 条上限）；真实返回→规范键；
  代码字典（`050300`/`060101` verified，品牌不收录）；缓存键/TTL/失效/额度保护/命中不重复调用；MCP 客户端脱敏与错误映射；
  高德 REST 分页/分类统计/无 key 降级；`tool_registry.json` 结构与密钥扫描；探测/取数门禁（未设 `RIA_REAL_MCP=1` 拒绝联网）。
- **T3**：参考店校准/显式锚点/未校准三优先级；默认不生效的品类配置锚点（D1 回归）；竞争单调不增；可达修正与店型权重；
  消费画像有限调整；T2 夹具端到端（未校准/显式锚点/参考店同尺度校准）；场景模板字段与来源完整性、`build_plan_draft`。
- **T4**：18 条代表性中文语句、纠正句、确认/拒绝/默认回复、短回答归一、多轮追问；确认门禁（未确认不进 `confirmed_payload`）；
  LLM 适配器（注入 `http_post` 离线验证 JSON 白名单、异常回落、确认/拒绝不调用 LLM）；`test_default_handle_message_never_calls_network`；
  D2 回归（「不想冒太大风险」→ conservative、「家人帮我看店」→ part_time）。
- **T5**：SQLite 往返（嵌套 `CalcResult/RevenueEstimate`）、版本隔离与自增、入参规范化、确认审计幂等、未确认 apply 拒绝、
  回退生成新版本（parent 链、历史不变）、对比行/delta/highlights/warnings、不可回本与缺 calc 退化、对比只读。
- **T6**：画像规则确定性/顺序/未知枚举；15 个风险码触发与排序；报告 12 章节与 `[S#]` 来源编号；
  绝对词零命中；mock 徽标与「指数非人数」；措辞软化。

## 4. 关键回归基线（0.4 节）

`tests/unit/test_calc_legacy.py` 逐项固化（容差 `1e-6`），`python3 main.py` 输出与改造前一致：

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

## 5. 覆盖率目标与实测

目标（`并行开发计划.md` 第 6 节）：**calc / revenue / plans ≥ 85%**，**agent / report ≥ 80%**。

实测（2026-12-29，`.venv/bin/python -m pytest -q --cov=ria --cov-report=term`，720 passed）：

| 模块 | 关键文件覆盖率 | 是否达标 |
|---|---|---|
| `ria.calc` | engine 97% / validation 95% / defaults 81%（合计约 94%） | ✅ |
| `ria.revenue` + `ria.scenarios` | model 89% / benchmarks 100% / templates 92%（合计约 90%） | ✅ |
| `ria.plans` | compare 94% / service 95% / schema 97%（合计约 95%） | ✅ |
| `ria.agent` | dialogue 90% / extract 82% / fields 82% / llm 85% / state 89%（合计约 85%） | ✅ |
| `ria.report` | rules 94% / risks 88% / builder 83% / config 79% / formatting 70% / advice 79%（合计约 84%） | ✅（合计 ≥80%；`formatting`/`config` 个别文件低于 80% 属展示与加载辅助） |
| `ria.location` | provider 89% / cache 89% / validation 86% / normalize 80% / codes 89% / mcp_client 76% / mcp_probe 39% / registry 92% | 参考（目标未单列；`mcp_probe` 为手工脚本不纳入默认测试） |
| `ria.contracts` | 92% | 参考 |
| **TOTAL** | **87%** | — |

如后续新增/调整测试导致覆盖率变化，以 `--cov-report=term` 的实测为准；T9 在验收阶段会重新统计。

## 6. 离线默认与真实 MCP 冒烟（默认跳过）

- **默认离线**：`tests/conftest.py` 设置 `LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_DATA_MONTH=202609`；
  `tests/unit/test_agent_llm.py::test_default_handle_message_never_calls_network` 用 monkeypatch 禁止 `urlopen`；
  位置层单测全部走离线 transport / 离线夹具；MCP 客户端测试注入 `transport` 不发网络请求。
- **真实 MCP 冒烟（可选、默认跳过）**：`ria/location/mcp_probe.py` 与 `scripts/record_fixtures.py` 都必须显式 `RIA_REAL_MCP=1`；
  未设置时直接中文提示并退出（不发起请求）。`mcp_probe` 单次运行硬上限 `MAX_REQUESTS = 5`（含 initialize/tools/list）；
  两者都不在 pytest 收集范围（`testpaths=["tests"]`，文件名不以 `test_` 开头）。详见 `docs/FIXTURES.md` 第 4 节。
- **真实 LLM**：本仓库不提供真实联网的 LLM 冒烟脚本；LLM 仅通过注入 fake / `http_post` 在单测中验证，缺 key 时回落规则抽取。
- **`scripts/smoke.sh`（T9 交付）**：约定为「离线优先」的一键冒烟（pytest、`python3 main.py`、`scripts/demo.py`、可选 Streamlit 短时启动、密钥扫描）；
  真实 MCP 冒烟应默认跳过，仅在显式环境变量下执行并记录调用次数与积分。当前尚未提供（T8 不创建该文件）。

## 7. 验证「可复现」的步骤（与 README 一致）

```bash
# 1) 全新虚拟环境（本机 uv 已验证；有 pip 的环境可用 python3 -m venv）
uv venv /tmp/ria-verify --python 3.12
uv pip install --python /tmp/ria-verify/bin/python -r requirements-dev.txt

# 2) 在全新环境跑测试 / 演示 / 旧基线（不依赖仓库 .venv）
/tmp/ria-verify/bin/python -m pytest -q
/tmp/ria-verify/bin/python scripts/demo.py --db /tmp/ria_verify_demo.db --report /tmp/ria_verify_demo.md
python3 main.py

# 3) Streamlit 短时启动检查（T7 交付后验证中文 5 视图；当前入口也可启动）
.venv/bin/python -m streamlit run app.py --server.headless true --server.port 8599
```

T8 的全新 venv 复现结果、Streamlit 启动检查与密钥扫描记录见 `docs/notes/T8.md`。

## 8. 排错速查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: streamlit/pandas/plotly/yaml/requests` | 没用 `.venv/bin/python` | 改用 `.venv/bin/python -m pytest` / `.venv/bin/python scripts/demo.py` |
| `RiaValidationError: 客单价必须大于 0` | 把 `build_plan_draft().params`（日客流/客单价为 0）直接传给 `compute` | 先用营收中值预填 `params.daily_customers / average_order_value` 再传 `revenue_inputs`（见 `docs/ARCHITECTURE.md` 第 9 节 D3） |
| `未找到任何内置示例夹具` | 把 `ria/location/fixtures/*.json` 删了或 `fixture_dir` 指错 | 恢复内置夹具；不要提交 `recorded_*.json` 覆盖示例 |
| 真实 MCP 模式报「未配置凭证」/ `RiaUnavailableError` | `.env` 缺 `AMAP_MCP_URL/AMAP_MCP_TOKEN` 或凭证失效 | 切回 `LOCATION_PROVIDER=mock`；按 `docs/SECURITY.md` 第 5 节核对/轮换 |
| `mcp_probe` / `record_fixtures` 报「拒绝联网」 | 未设置 `RIA_REAL_MCP=1` | 正常保护；确需取数时显式设置并先用 `--dry-run` |
| 测试在 `data/` 生成缓存文件 | 调用了默认 `get_provider()` 且未传 `cache_path` | 集成/UI 测试请传 `cache_path=tmp_path/...` 或 `use_cache=False`；`data/` 已被忽略 |
