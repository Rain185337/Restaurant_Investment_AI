# 验收报告（ACCEPTANCE）

> 任务：**T9（qa-e2e，Wave 3）** · 交付物：`tests/integration/**`、`tests/e2e/**`、`tests/acceptance/**`、`scripts/smoke.sh`、`docs/ACCEPTANCE.md`、`docs/notes/T9.md`
> 范围：对 30 项基础功能中的 **23 项未完成清单**逐项验收（7、8、10–30），并对 7 项已完成基线（1、2、3、4、5、6、9）做回归；
> 全部默认离线（`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`、`RIA_REAL_MCP=0`、`RIA_DATA_MONTH=202609`），不调用真实 MCP / LLM / 外网，数据库与缓存写入临时目录。

---

## 1. 环境信息

| 项 | 值 |
|---|---|
| 验收日期 | 2026-12-29（Asia/Shanghai） |
| 工作目录 | `/home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI` |
| 项目 venv | `.venv/`（Python 3.12.3，`uv` 创建） |
| 系统 Python | Python 3.12.3（`python3 main.py` 纯标准库路径） |
| 运行依赖（`requirements.txt`，固定版本） | streamlit 1.69.0 · pandas 3.1.2 · plotly 7.3.0 · requests 2.34.2 · python-dotenv 1.2.5 · PyYAML 6.0.5 |
| 开发/测试依赖（`requirements-dev.txt`） | 上列 + pytest 9.2.0 · pytest-cov 7.1.0 |
| 依赖管理（uv） | 依赖声明 `pyproject.toml`（`dependencies` + `dependency-groups.dev`）；锁定 `uv.lock`（`uv lock`，47 包）；`uv sync --frozen` 准备 `.venv`；`uv.lock` 复现验证：`UV_PROJECT_ENVIRONMENT=/tmp/ria-uv-verify uv sync --frozen` → pytest 911 passed / demo 退出码 0 |
| 位置数据模式 | `LOCATION_PROVIDER=mock`（T2 内置示例夹具；全部 `is_mock=True`，非真实 MCP、非实时） |
| 抽取模式 / 真实开关 | `RIA_LLM_PROVIDER=none`（规则抽取）· `RIA_REAL_MCP=0`（真实 MCP 硬关闭） |
| 数据月份 | `RIA_DATA_MONTH=202609` |
| 全新 venv 复现 | `/tmp/ria-t9-verify`（`uv venv --python 3.12` + `uv pip install -r requirements-dev.txt`，见 §2）；uv 锁定复现：`UV_PROJECT_ENVIRONMENT=/tmp/ria-uv-verify uv sync --frozen` → 911 passed（2026-12-29 补充验证） |

> 说明：本环境系统 Python 无 pip/ensurepip，依赖装在项目 `.venv/`；`python3 main.py`、`python3 -c "import ria.contracts"` 等纯标准库路径仍可用系统 Python 运行。

---

## 2. 执行命令与结果汇总

| 检查项 | 命令 | 结果 |
|---|---|---|
| 全量测试（含 T9 新增） | `.venv/bin/python -m pytest -q` | ✅ **911 passed, 0 xfailed**（约 23s；D6 已修复，原 xfail 用例转 PASS） |
| 分层测试（T9 新增） | `.venv/bin/python -m pytest tests/integration tests/e2e tests/acceptance -q` | ✅ **81 passed**（集成 20 / E2E 1 / 验收 60；约 5.5s） |
| 覆盖率 | `.venv/bin/python -m pytest --cov=ria --cov-report=term-missing -q` | ✅ 911 passed；TOTAL **87%**（calc 95% / revenue 89% / scenarios 92% / plans 96% / agent 85% / report 87% / location 84% / ui 83%），见下方「覆盖率实测」 |
| 旧基线（系统 Python） | `python3 main.py` | ✅ 退出码 0；305000 / 81000 / 63850 / 17150 / 17.784256… / 保本 101.14→102 / 月保本营收 54615.38 / 超支 5000 / 三情景 29624·17150·5324 |
| 离线演示 | `.venv/bin/python scripts/demo.py --db /tmp/… --no-report` | ✅ 退出码 0；8 步全流程；输出含「示例数据」「指数不是人数」「不构成投资建议」 |
| 一键冒烟脚本 | `bash scripts/smoke.sh` | ✅ **6/6 步骤 PASS**（环境 → 全量 pytest → main 基线 → demo → 前端构建 + FastAPI/SPA + Playwright 无头冒烟 → 密钥扫描），退出码 0 |
| FastAPI/SPA 短时启动 | `RIA_PORT=8732 RIA_DB_PATH=/tmp/… RIA_LOCATION_CACHE_PATH=/tmp/… uv run python app.py` + `curl --noproxy '*' http://127.0.0.1:8732/api/v1/health` 与 `/` | ✅ `/api/v1/health` HTTP **200**、`/` HTTP **200**（返回 `frontend/dist/index.html`）；验证后已 kill 进程并清理临时 DB / 日志（注意本机有 HTTP(S)_PROXY，需 `--noproxy '*'`） |
| 全新 venv 复现 | `uv venv /tmp/ria-t9-verify --python 3.12 && uv pip install --python /tmp/ria-t9-verify/bin/python -r requirements-dev.txt` → `/tmp/ria-t9-verify/bin/python -m pytest -q`、`scripts/demo.py --no-report`、`main.py` | ✅ 见下方「全新 venv 复现结果」 |
| 密钥与数据检查 | 见 §6（`git check-ignore .env`、全仓真实值比对、`.env.example`、`git status --short`、`data/` 清理） | ✅ 通过（0 命中；`data/` 无运行残留） |
| 暂存区检查 | `git diff --cached --name-only` | ✅ 空（未执行任何 git 写操作） |

### 覆盖率实测

`.venv/bin/python -m pytest --cov=ria --cov-report=term-missing -q`（含单元 / UI / 集成 / E2E / 验收全部用例）：

| 模块 | 关键文件覆盖率（term-missing 实测） | 目标 | 结论 |
|---|---|---|---|
| `ria.calc` | **95%**：engine 97% / validation 96% / defaults 83% | ≥ 85% | ✅ |
| `ria.revenue` + `ria.scenarios` | **89%** + **92%**：model 89% / benchmarks 100% / templates 92% | ≥ 85% | ✅ |
| `ria.plans` | **96%**：compare 96% / service 95% / schema 97% | ≥ 85% | ✅ |
| `ria.agent` | **85%**：dialogue 91% / extract 82% / fields 82% / llm 85% / state 89% | ≥ 80% | ✅ |
| `ria.report` | **87%**：rules 94% / risks 87% / builder 87% / advice 84% / config 79% / formatting 74% | ≥ 80% | ✅ |
| 参考：`ria.location` / `ria.ui` | 84% / 83% | 未单列 | 参考 |
| **TOTAL** | **87%**（10,242 statements，未覆盖 1,013；含 branch 覆盖） | — | — |

### 全新 venv 复现结果

参考 README 第 2 节「方式 A」：

```bash
rm -rf /tmp/ria-t9-verify
uv venv /tmp/ria-t9-verify --python 3.12
uv pip install --python /tmp/ria-t9-verify/bin/python -r requirements-dev.txt
/tmp/ria-t9-verify/bin/python -m pytest -q
/tmp/ria-t9-verify/bin/python scripts/demo.py --db /tmp/ria_t9_demo.db --no-report
/tmp/ria-t9-verify/bin/python main.py
```

结果（实测）：

| 步骤 | 结果 |
|---|---|
| `uv venv /tmp/ria-t9-verify --python 3.12` | ✅ Using CPython 3.12.3 |
| `uv pip install --python /tmp/ria-t9-verify/bin/python -r requirements-dev.txt` | ✅ 安装成功（streamlit 1.69.0 / pandas 3.1.2 / plotly 7.3.0 / requests 2.34.2 / python-dotenv 1.2.5 / PyYAML 6.0.5 / pytest 9.2.0 / pytest-cov 7.1.0；`test_item26` 断言 installed == requirements 版本通过） |
| `/tmp/ria-t9-verify/bin/python -m pytest -q` | ✅ **911 passed, 0 xfailed**（23.9s） |
| `/tmp/ria-t9-verify/bin/python scripts/demo.py --db /tmp/... --no-report` | ✅ 退出码 0（8 步全流程，含 mock/指数/免责声明） |
| `/tmp/ria-t9-verify/bin/python main.py` | ✅ 退出码 0；初始投入 305000.0 / 月净利 17150.0 / 回本 17.784256559766764 |

### 新增测试分层与数量（T9 交付）

| 层级 | 文件 | 说明 |
|---|---|---|
| 契约测试 | `tests/integration/test_contracts_provider.py`、`tests/integration/test_contracts_services.py` | LocationProvider 协议 / SiteSnapshot 规范键；冻结签名（compute / estimate / dialogue 五入口 / report / PlanService）；旧 API 兼容与 `main.py` 基线子进程 |
| 集成测试 | `tests/integration/test_pipeline.py`（含 D6 回归用例，已转 PASS） | mock snapshot → estimate → apply_profile_rules → compute → evaluate_risks → build_report → PlanService 保存/确认/对比/回退/应用 → 再读回一致；未校准无失真；同口径参考店校准；D3 模板直接链路；画像规则对照；报告无绝对词（含方案对比） |
| E2E（AppTest） | `tests/e2e/test_full_flow_e2e.py`、`tests/e2e/helpers.py`、`tests/e2e/conftest.py` | 对话原句 → 确认 → 两候选点查询 → 套用/调整参数 → 测算 → 保存 v1/v2 → 对比 → 回退 v3 → 确认/应用 → 报告 + 中文文案 / 无未捕获异常 |
| 验收矩阵 | `tests/acceptance/test_acceptance_matrix.py` | 清单 7 / 8 / 10–24 / 29（`test_itemNN_*`，含 D6 对比表软化、R3 defaults_used 风险与来源、R4 budget_over） |
| 验收·基线 | `tests/acceptance/test_baseline_regression.py` | 清单 1 / 2 / 3 / 4 / 5 / 6 / 9 |
| 验收·UI | `tests/acceptance/test_acceptance_ui.py` | 清单 28（中文 5 视图 / 中文报告 / 下载文件名 / 无绝对词） |
| 验收·文档与依赖 | `tests/acceptance/test_acceptance_docs.py` | 清单 25 / 26 / 27 |
| 验收·安全 | `tests/acceptance/test_acceptance_security.py` | 清单 30（`.env` 未入库 / 全仓扫描 / `.env.example` / 脱敏 / mock 标识） |
| 冒烟脚本 | `scripts/smoke.sh` | 离线一键：环境 → pytest → `main.py` → `demo.py --no-report` → AppTest → 密钥扫描；中文分节 + PASS/FAIL 汇总 |

---

## 3. 23 项验收矩阵（清单 7、8、10–30）

> 结果口径：**PASS** = 自动化测试 + 可复现命令/文档证据齐全；N/A 需说明原因（本轮无 N/A）。

| 清单项 | 功能 | 主责 | 结果 | 证据（测试 / 命令 / 文档） | 备注 |
|---:|---|---|---|---|---|
| 7 | 参数敏感性分析 | T1（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item07_sensitivity_adaptive_tiers_and_tornado`；`tests/unit/test_calc_sensitivity.py`；`tests/e2e/test_full_flow_e2e.py`（龙卷风图）；`docs/MODEL.md` §2.8 | 自适应档位：基准 150 → 90/120/150/180/210，基准 500 → 300/400/500/600/700；龙卷风 5 因子按 `swing` 降序，`initial_investment` 目标为 `payback_months` |
| 8 | 参数校验与边界 | T1（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item08_validation_rejects_invalid_params_with_chinese_messages`（11 组）、`::test_item08_validation_rejects_bad_level_and_range_with_chinese_messages`；`tests/unit/test_calc_validation.py`；`tests/ui/test_ui_helpers.pyerrors.py`（中文错误展示） | 面积 0 / 客单价 0 / 负值 / 非整数 / 食材率 / 税率 / 营业天数 / 档位 / 区间非法均为中文 `RiaValidationError` |
| 10 | 自然语言收集 8 类信息 | T4（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item10_chinese_utterances_extract_fields`（14 条中文语句）、`::test_item10_demo_sentence_collects_eight_categories_through_dialogue`；`tests/unit/test_agent_extract.py`（149 条）；`tests/ui/test_ui_helpers.pydialogue.py`；`tests/e2e/test_full_flow_e2e.py` | 演示原句抽齐 8 类信息；品牌不误抽；店型为规则推断（待确认） |
| 11 | 多轮澄清 / 补全 / 默认建议 | T4（协作 T3/T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item11_multi_turn_clarification_defaults_and_confirmation`；`tests/unit/test_agent_dialogue.py`（10 轮追问）；`tests/ui/test_ui_helpers.pydialogue.py` | 一次只问一个关键缺项、不重复追问；默认建议带来源且保持 `ai_inferred_unconfirmed`，确认后才进入 `confirmed_payload()` |
| 12 | AI 解读 / 通俗建议 | T6（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item12_report_plain_language_advice_and_disclaimer`、`::test_item12_report_with_comparison_has_no_forbidden_words`；`tests/integration/test_pipeline.py::test_report_with_comparison_softens_absolute_words_d6`（D6 回归，已 PASS）；`tests/unit/test_report_builder.py`（62）、`test_report_advice.py`（7）；`tests/e2e/test_full_flow_e2e.py` 报告页 | 条件式建议（「若月租金…」「若日客流…可能…」）+ 最值得先核实三件事 + 免责声明；**D6 已修复关闭**：报告含方案对比时对比表列/行/单元格/差值均经 `soften_absolute_wording`（保证→承诺 等），全文禁用词 0 命中 |
| 13 | 按画像调整参数与报告 | T6（协作 T4/T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item13_profile_rules_adjust_params_and_report`；`tests/integration/test_pipeline.py::test_profile_rules_change_compute_results`；`tests/acceptance/test_acceptance_ui.py`、`tests/e2e/test_full_flow_e2e.py`（界面规则表）；`tests/ui/test_ui_helpers.pyflow.py::test_profile_rules_include_budget_over_and_match_report`；`docs/notes/T6.md` | 新手/老手（爬坡 3 vs 0 月）；全职/兼职/托管（店长费 0 / 3600 / 6000）；保守/进取（悲观客流 0.75 vs 0.8）；报告 `profile_adaptation` + `applied_rules`；**R4 已修复**：界面规则表带 `calc`（含 `budget_over`），与报告 `AppliedRule` 一致；默认未核对成本参数标为示例默认值（R3） |
| 14 | 多方案对比 | T5（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item14_multi_plan_comparison`；`tests/integration/test_pipeline.py::test_full_pipeline_dialogue_to_plan_roundtrip`；`tests/unit/test_plans_compare.py`；`tests/e2e/test_full_flow_e2e.py`（并排表）；`tests/ui/test_ui_helpers.pyflow.py` | 6 行指标（投入 / 营收区间 / 净利区间 / 回本 / 保本 / 关键风险）、基线 delta、显式基准列、不可回本为 `None`、固定免责；对比只读不变量 |
| 15 | 保存 / 版本 / 回退 / 确认后应用 | T5（协作 T4/T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item15_save_version_rollback_and_confirmed_apply`；`tests/integration/test_pipeline.py`；`tests/unit/test_plans_service.py`；`tests/e2e/test_full_flow_e2e.py`（历史页） | SQLite 往返（新实例重开一致）、版本号自增 v1/v2/v3、回退复制生成新版本（`parent_version_id` 指向来源、旧版本不变、不删除）、未确认 apply 中文拒绝、确认后 apply 写审计 |
| 16 | 云睿 MCP 接入 | T2（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item16_mcp_mock_and_real_switch`；`tests/integration/test_contracts_provider.py`；`tests/unit/test_location_mcp_client.py`、`test_location_charge.py`；真实只读探测记录 `docs/notes/T2.md` §2 | mock 默认离线可用；`RIA_REAL_MCP=0` 硬关闭并给中文提示；`mcp_probe` 未设 `RIA_REAL_MCP=1` 拒绝联网；**真实 MCP 冒烟为可选、本轮不执行**（T2 已于 W1 完成 5 次只读探测，累计 3.0 积分） |
| 17 | 地址解析 / AOI / 围栏 / 候选点 | T2（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item17_address_resolution_candidates_and_codes`；`tests/unit/test_location_validation.py`（52）、`test_location_codes.py`（11）、`test_location_amap.py`（19）；`tests/e2e/test_full_flow_e2e.py` 两候选点查询 | 关键词/店型打分排序、中文品类→分类代码（050300 实测 verified / 050700 标注未实测）、月份/半径/WKT 中文校验、候选点列表/选择/查询 |
| 18 | 客群画像展示并进入模型 | T2+T3（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item18_demographics_feed_revenue_model`；`tests/unit/test_revenue_adjustments.py`；`tests/ui/test_ui_helpers.pyviews.py`（客群画像卡片/图表）；`docs/MODEL.md` §4.6 | 消费水平倾斜度 → 客单价有限调整（±18%：高位 1.18 / 低位 0.82）；画像键齐全；假设说明来源；TGI / 年龄 / 性别展示 |
| 19 | 日型 / 时段客流规律 | T2+T3（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item19_day_type_and_hourly_traffic_feed_model`；`tests/unit/test_revenue_calibration.py`；`tests/e2e/test_full_flow_e2e.py` 位置页日型/小时 | 日型权重 70/25/5 进入综合日指数（工作日重 vs 周末重结果不同）；高峰时段识别 17/18/19 点与占比；小时键 0–23；指数不是人数 |
| 20 | 竞争供给分析 | T2+T3（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item20_competition_adjustment_monotonic`；`tests/unit/test_revenue_adjustments.py`；`tests/integration/test_contracts_provider.py`；UI `tests/ui/test_ui_helpers.pyviews.py` | 数量/密度/半径/明细截断标记；竞争越强修正单调不增（1.0 → <1.0，下限 0.70）；假设注明「点位数量可能包含同一商场分区」 |
| 21 | 可达性分析 | T2+T3（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item21_reach_adjustment_monotonic_and_store_weights`；`tests/unit/test_revenue_adjustments.py`；`tests/ui/test_ui_helpers.pyviews.py` | 步行 15 分钟覆盖面积越大修正越高；社区店权重 1.0 > 商场店 0.5（同面积 1.10 vs 1.05）；单位 km²、非人数 |
| 22 | 位置驱动营收区间 / 保本 / 回本 | T1+T3（协作 T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item22_location_driven_revenue_ranges_breakeven_payback`；`tests/integration/test_pipeline.py::test_uncalibrated_without_anchor_has_no_scale_distortion`、`::test_reference_store_same_scale_calibration`；`tests/e2e/test_full_flow_e2e.py` | 两站点同口径下客流/营收取值不同；三区间（日客流/客单价/月营收）进入 `compute` 与报告；默认未校准有警示；社区店模板正回本 / 商场店模板负净利 `payback=None` + 中文 `payback_note` |
| 23 | 来源 / 口径 / 假设展示 | T6（协作 T2/T3/T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item23_source_traceability_across_pipeline`；`tests/integration/test_pipeline.py::test_report_disclaimer_sources_and_no_absolute_words`；`tests/acceptance/test_acceptance_ui.py`（示例默认值来源 + 核对后转用户确认）；`tests/unit/test_calc_engine.py`（`defaults_used` 4 条）；`docs/MODEL.md` | `SourceRef` 贯穿快照 → 营收 → 计算（成本明细/汇总）→ 报告（`[S#]` 编号 + 附录）；mock 徽标；「指数不是人数 / 非实时」固定提示；每个关键指标有来源；**R3 已修复**：`defaults_used=True` 时成本明细/汇总来源为「参数表单值（初始为示例默认值，需按实际核实）」（`assumption`，不再误标「用户输入」），勾选核对后转回用户确认（`user`） |
| 24 | 商场店 / 社区店两场景演示 | T3（协作 T7/T8） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item24_two_scene_templates_and_chains`；`tests/unit/test_scenarios.py`（22）；`scripts/demo.py`（8 步，退出码 0）；`docs/DEMO.md`；`tests/e2e/test_full_flow_e2e.py`（模板切换） | 两套模板字段/段落/来源完整且可编辑；两链路可算并体现成本/回本差异；命令行演示与 UI 5 视图路径见 `docs/DEMO.md` / `docs/notes/T7.md` |
| 25 | 模型 / 参数 / 测试说明文档 | T8（协作 T1/T3/T6/T9） | PASS | `tests/acceptance/test_acceptance_docs.py::test_item25_docs_exist_and_match_model_defaults_and_commands`；`README.md`、`docs/{MODEL,DEMO,TESTING,SECURITY,FIXTURES,ARCHITECTURE}.md`、`docs/notes/T0–T9.md` | 文档引用的代码/配置路径均存在；公式/默认值与代码一致；过时状态已由 T8 在 W3 定稿刷新（911 passed、16 类风险、`defaults_used`、`COST_DEFAULTS_USED`，见 `docs/notes/T8.md` §11） |
| 26 | 依赖与可复现启动 | T0+T8（协作 T9） | PASS | `tests/acceptance/test_acceptance_docs.py::test_item26_dependencies_pinned_and_entrypoints_available`；`bash scripts/smoke.sh`；全新 venv 复现（§2）；`uv run python app.py` headless 健康检查 HTTP 200（§2） | `requirements*.txt` 固定版本与实际安装一致；入口 `app.py` / `main.py` / `scripts/demo.py` / `scripts/smoke.sh` 可用；默认离线一条命令可启动 |
| 27 | 自动化测试 | T9（协作全部） | PASS | `.venv/bin/python -m pytest -q` → **911 passed, 0 xfailed**；覆盖率见 §2；`tests/unit`（792）+ `tests/ui`（38）+ T9 新增 **81** 收集项（集成 20 / E2E 1 / 验收 60）；`bash scripts/smoke.sh` 6/6 PASS；本文件 | 原 1 xfailed（D6）已修复并转 PASS；23 项与 7 项基线逐项有证据 |
| 28 | 中文界面与中文报告 | T7（协作 T9） | PASS | `tests/acceptance/test_acceptance_ui.py::test_item28_chinese_ui_and_chinese_report`；`tests/e2e/test_full_flow_e2e.py`；`tests/ui/**`（38 条）；报告下载文件名 `开店投资分析报告_<站点>_<日期>.md` | 5 视图导航/按钮/图表中文轴与图例/错误提示/报告 Markdown/下载名全中文；**R3 界面**：日客流/客单价默认 0（不回填 est 中位）、成本默认值标「示例默认值」并提供「成本参数来源核对」勾选（勾选后转用户确认）；`st.download_button` 实际下载内容受 AppTest 限制，用 session_state 下载内容 == `report.markdown` + 纯函数单测组合覆盖 |
| 29 | 风险提示 / 免责 / 确认机制 | T6（协作 T4/T5/T7） | PASS | `tests/acceptance/test_acceptance_matrix.py::test_item29_risk_rules_disclaimer_and_confirmation_gate`；`tests/unit/test_report_risks.py`（24）；`tests/unit/test_agent_dialogue.py`；`tests/ui/test_ui_helpers.pyerrors.py`；`tests/acceptance/test_acceptance_ui.py`、`tests/e2e/test_full_flow_e2e.py`（草稿 apply 被拒、报告含 `COST_DEFAULTS_USED`） | **16 类风险规则**（新增 `COST_DEFAULTS_USED`：成本参数为示例默认值未核对；`defaults_used=True` 时触发，`False`/缺失不触发），high→medium→low 排序，中文证据/说明/建议；未确认字段风险；确认门禁；免责声明（不构成投资建议 + 模型局限）在报告与 UI 可见；未确认版本 apply 中文拒绝；报告与 UI 同步展示默认值来源与 `COST_DEFAULTS_USED` |
| 30 | 凭证与密钥安全 | T2+T8（协作 Lead/T9） | PASS | `tests/acceptance/test_acceptance_security.py::test_item30_git_ignores_env_and_has_no_staged_or_data_files`、`::test_item30_local_env_values_never_appear_in_repository_files`、`::test_item30_env_example_has_no_real_values_and_lists_all_variables`、`::test_item30_mcp_errors_redact_token_and_outputs_have_no_credentials`；`docs/SECURITY.md`；`scripts/smoke.sh` 步骤 6 | `.env` 被忽略且未入库/无历史；本地真实值全仓比对 0 命中（不打印值）；`.env.example` 敏感项留空、变量列全；MCP 异常 token → `***`；报告无凭证/Bearer；泄露轮换说明齐全；mock 标识齐全 |

**N/A 说明**：本轮 23 项全部有可复现实证并判定 PASS，**无 N/A 项**。唯一「可选、本轮不执行」的是清单 16 的**真实 MCP 在线冒烟**（需显式 `RIA_REAL_MCP=1` 且消耗积分；T2 已在 Wave 1 完成 5 次只读探测并记录于 `docs/notes/T2.md` §2，本轮按任务书不再真实调用；离线 mock 与门禁测试已覆盖）。

---

## 4. 基线 7 项回归（清单 1、2、3、4、5、6、9）

基线由 `tests/unit/test_calc_legacy.py`（T1 建立，T9 维护）逐项固化（容差 `1e-6`）；T9 在 `tests/acceptance/test_baseline_regression.py` 再以验收视角固化，并以 `python3 main.py`（§2）与 `scripts/smoke.sh` 步骤 3 重复验证。旧 API 兼容由 `tests/integration/test_contracts_services.py::test_legacy_investment_calculator_exports_and_baseline`、`::test_main_py_runs_with_legacy_baseline` 覆盖。

| 清单项 | 功能 | 基线值 | 结果 | 证据 |
|---:|---|---|---|---|
| 1 | 初始投入明细与合计 | 305,000 = 80,000 + 30,000 + 60,000 + 100,000 + 15,000 + 20,000 | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item01_initial_investment_breakdown`；`tests/unit/test_calc_legacy.py` |
| 2 | 月营收 / 成本 / 净利 | 81,000 / 63,850 / 17,150（净利率 21.17%） | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item02_monthly_revenue_cost_profit`；`tests/unit/test_calc_legacy.py` |
| 3 | 回本 / 静态 ROI | 17.7842565598 个月；月 ROI 5.623%，年化 67.475% | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item03_payback_and_roi`；`tests/unit/test_calc_legacy.py` |
| 4 | 盈亏平衡 | 日客流 101.1396 → 取整 102；月保本营收 54,615.3846；固定月成本 35,500 | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item04_break_even`；`tests/unit/test_calc_legacy.py` |
| 5 | 预算评估 | 预算 300,000 时 `over`，超支 5,000 | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item05_budget_assessment`；`tests/unit/test_calc_legacy.py` |
| 6 | 乐观 / 中性 / 悲观 | 月净利 29,624 / 17,150 / 5,324；回本 10.2957 / 17.7843 / 57.2878 个月 | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item06_three_scenarios`；`tests/unit/test_calc_legacy.py` |
| 9 | 参数调整重算 | 日客流 / 食材率 / 月租金变化后结果确定性重算；非法参数中文拒绝 | PASS | `tests/acceptance/test_baseline_regression.py::test_baseline_item09_param_change_recomputes_stable_results`；`tests/e2e/test_full_flow_e2e.py`（月租金 5500→5200 → 月净利 +300 自动重算）；`tests/ui/test_ui_helpers.pyviews.py` |

> 有意差异（已在 `docs/MODEL.md`、`docs/notes/T1.md` 记录）：参数校验更严格（中文错误）；敏感性档位围绕基准自适应（基线 150 → 90~210），其余旧 API 默认结果不变。

---

## 5. 缺陷清单、残余风险与说明

### 5.1 缺陷清单（编号 / 严重级 / 归属 / 状态）

| 编号 | 严重级 | 归属 | 现象与复现 | 期望 / 实际 | 状态 |
|---|---|---|---|---|---|
| **D6** | 低 | **T6**（`ria/report/builder.py`） | mock 全链路：对话/模板 → `estimate` → `apply_profile_rules` → `compute` → `PlanService.save_version` 两个版本 → `svc.compare([v1,v2])` → `build_report(version, calc, revenue, comparisons)`。复现用例：`tests/integration/test_pipeline.py::test_report_with_comparison_softens_absolute_words_d6` | 期望：报告全文不含 `FORBIDDEN_ABSOLUTE_WORDS`（保证/稳赚/一定赚钱/肯定赚/包赚/必然/绝对）。原实际：`report.markdown` 的「方案对比」表「关键风险」行直接渲染 `compare()` 的 `key_risks` 文本（来自 T3 营收 warnings「…不是保证值」），未经过 `soften_absolute_wording`，markdown 出现「保证」 | **已修复关闭（T6 W3 修复；T9 复核通过）** |

**D6 关闭证据**：
- T6 修复：`ria/report/builder.py::_build_comparison_section` 对列标签/行标签/单元格/差值统一 `soften_absolute_wording`（另 `advice.py` 优化否定句软化：`不是保证值` → `不构成承诺`，行业术语「保证金」不误改）；T6 新增 `tests/unit/test_report_advice.py`（7 条）与 `test_report_builder.py` 回归。
- T9 复核：移除 `test_report_with_comparison_softens_absolute_words_d6` 的 `@pytest.mark.xfail` 后该用例 **PASS**；验收新增 `tests/acceptance/test_acceptance_matrix.py::test_item12_report_with_comparison_has_no_forbidden_words`（向对比表 `key_risks` 注入全部禁用词后报告 markdown 0 命中且保留中性措辞「承诺收益/通常盈利/完全可靠」）也 PASS。
- 复跑命令：`.venv/bin/python -m pytest tests/integration/test_pipeline.py::test_report_with_comparison_softens_absolute_words_d6 tests/acceptance/test_acceptance_matrix.py::test_item12_report_with_comparison_has_no_forbidden_words -q` → 2 passed。

### 5.2 W3 回归修复验证（D6 / R3 / R4）

| 项 | 归属 | 修复要点 | T9 验收证据 |
|---|---|---|---|
| **D6**（已关闭） | T6 | 对比表列/行/单元格/差值禁用词软化；否定句软化不再产生「不是承诺值」 | `tests/integration/test_pipeline.py::test_report_with_comparison_softens_absolute_words_d6`（PASS）；`tests/acceptance/test_acceptance_matrix.py::test_item12_report_with_comparison_has_no_forbidden_words`；`tests/unit/test_report_advice.py` |
| **R3**（报告/来源/UI） | T6 + T1 + T7 | 新增第 16 类风险 `COST_DEFAULTS_USED`（`params.extras.defaults_used=True` 时提示成本参数为示例默认值未核对）+ 报告假设/meta/UI 徽标；T1 `defaults_used=True` 时成本明细/汇总来源改为 `参数表单值（初始为示例默认值，需按实际核实）`（`assumption`，不再误标「用户输入」）；T7 界面日客流/客单价默认 0、不再回填 est 中位，新增「成本参数来源核对」勾选（勾选后 `defaults_used=False` 转用户确认） | `tests/acceptance/test_acceptance_matrix.py::test_item29_risk_rules_disclaimer_and_confirmation_gate`（COST_DEFAULTS_USED + T1 来源联动 + 报告 meta）；`tests/acceptance/test_acceptance_ui.py`（默认示例值/核对勾选/报告 `COST_DEFAULTS_USED`）；`tests/e2e/test_full_flow_e2e.py`（版本 `defaults_used=True`、报告风险与徽标）；`tests/unit/test_report_risks.py`（24）、`tests/unit/test_calc_engine.py`（161）、`tests/ui/**`（38） |
| **R4**（界面规则表） | T7 | 界面规则表带 `calc`（`apply_rules_with_calc`，含 `budget_over`），与报告 `AppliedRule` 一致 | `tests/acceptance/test_acceptance_matrix.py::test_item13_profile_rules_adjust_params_and_report`（带 calc 的 `budget_over`）；`tests/acceptance/test_acceptance_ui.py`（预算 305,000 > 300,000 → 规则表含 `budget_over`/「超预算」）；`tests/e2e/test_full_flow_e2e.py`（商场店模板 `budget_over`）；`tests/ui/test_ui_helpers.pyflow.py::test_profile_rules_include_budget_over_and_match_report` |

### 5.3 残余风险与已知边界

1. **真实 MCP / 真实 LLM 在线路径本轮不执行**：按任务书与 T2/T4 记录，默认离线；真实 MCP 门禁（`RIA_REAL_MCP=0` 硬关闭、`mcp_probe` 无开关拒绝联网）与脱敏均有测试；真实 LLM 仅离线注入验证。后续若做在线冒烟，需显式开关并记录积分。
2. **Streamlit 浏览器端交互限制**：AppTest 不执行真实浏览器（Plotly 悬浮、滚动、`st.download_button` 实际下载内容不可读）；已用「AppTest 页面流程 + session_state 下载载荷 == report.markdown + 纯函数单测」组合覆盖，并在 `tests/e2e` 文件头说明边界。
3. **默认未校准口径**：演示原句（无参考店/无锚点）为 `uncalibrated`，相对热度 = 1.0 并警告；社区店模板可看到正回本，商场店模板净利为负（`payback=None` + 中文说明）。这是 T3/T1 的正确口径，不是缺陷；正回本位置差异演示用「社区店模板」或「同口径参考店校准」（见 `docs/DEMO.md`）。
4. **文档状态文字已由 T8 定稿**：`README.md` / `docs/{MODEL,DEMO,TESTING,SECURITY,FIXTURES,ARCHITECTURE}.md` 中与 W3 修复相关的状态（测试总数 911 passed、`COST_DEFAULTS_USED` 16 类风险、`defaults_used`/默认值核对说明、`test_amap.py` 清理等）已由 T8 在 W3 定稿刷新（见 `docs/notes/T8.md` §11）；T9 仅维护本文件与 `docs/notes/T9.md`。
5. **T2 夹具小时客流仅 17/18/19 点、`dining_consumption_level` 为价格段桶键**：T2/T3 已在各自 notes 说明；模型按可用数据降级并给 warning，T9 集成测试按实际行为断言。
6. **数据清理**：所有 T9 测试使用 `tmp_path` / 临时目录；`tests/conftest.py` 已由 Lead 隔离缓存路径（`RIA_LOCATION_CACHE_PATH`），既有单测不再写 `data/`；验收交付前 `data/` 已清空。旧仓库根目录 `test_amap.py`（遗留手工脚本）由 T8 清理（不在 T9 路径）。`git status --short` 仅显示 T9 新增交付物。

---

## 6. 安全与密钥扫描结论

| 检查 | 方法（不打印任何凭证值） | 结果 |
|---|---|---|
| `.env` 未入库 | `git check-ignore -v .env`；`git ls-files \| grep -x .env`；`git log --all --oneline -- .env` | ✅ 命中 `.gitignore`；未跟踪；无历史提交 |
| 全仓真实值比对 | 读取本地 `.env` 中敏感变量值，在内存中逐文件比对（排除 `.env` / `.git` / `.venv` / `__pycache__` / `.pytest_cache` / `data` / `.pi` / `.coverage`） | ✅ 凭证值命中 **0**（`tests/acceptance/test_acceptance_security.py` + `scripts/smoke.sh` 步骤 6） |
| `.env.example` 无真实值 | 解析赋值行，敏感项（`AMAP_MCP_URL` / `AMAP_MCP_TOKEN` / `AMAP_API_KEY` / `LLM_API_KEY`）必须为空；变量清单齐全 | ✅ 全部留空；包含全部 18+ 变量（含 `RIA_REAL_MCP`）；默认 `LOCATION_PROVIDER=mock` / `RIA_LLM_PROVIDER=none` |
| 异常/日志/报告不打印 token | 离线注入 transport 返回含 token 的错误 → 异常消息含 `***` 且不含 token；报告 markdown/summary/disclaimer 不含 `Bearer` / `AMAP_MCP_TOKEN` / 本地真实值 | ✅ `tests/acceptance/test_acceptance_security.py::test_item30_mcp_errors_redact_token_and_outputs_have_no_credentials` |
| mock 数据标识 | `SiteSnapshot.is_mock`、`SourceRef.is_mock`、`est.is_mock`、报告 `meta.is_mock`、markdown「示例数据 / 指数不是人数 / 非实时」、UI 徽标 | ✅ 集成 / E2E / 验收 UI 断言 |
| 暂存区与运行数据 | `git diff --cached --name-only` 为空；`git status --short` 仅 T9 新增文件；`data/` 无测试残留 | ✅ |
| 轮换与扫描说明 | `docs/SECURITY.md` 第 4/5 节（扫描命令、泄露轮换 6 步） | ✅ 文档在库 |

**真实模式说明**：真实云睿 MCP / 高德 REST / LLM 需要本地 `.env` 凭证并显式切换（`LOCATION_PROVIDER=mcp`、`RIA_REAL_MCP=1` 仅用于受控脚本）；默认 mock 模式不联网、不消耗积分。T2 在 W1 已完成 5 次只读探测（`initialize`、`tools/list`、`place_text`、点位数量 0.5 分、围栏常驻 2.5 分，累计 3.0 积分 / 3000），记录于 `docs/notes/T2.md` §2；T9 本轮未发起任何真实调用。

---

## 7. 复现步骤（评审可直接执行）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI

# 1) 一键离线冒烟（环境 → 全量 pytest → main.py 基线 → demo.py → AppTest → 密钥扫描）
bash scripts/smoke.sh

# 2) 全量测试 + 覆盖率
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest --cov=ria --cov-report=term-missing -q

# 3) 分层测试
.venv/bin/python -m pytest tests/integration tests/e2e -q
.venv/bin/python -m pytest tests/acceptance -q

# 4) 旧基线 / 离线演示
python3 main.py
.venv/bin/python scripts/demo.py --db /tmp/ria_demo.db --no-report

# 5) 前端构建 + FastAPI/SPA 短时启动（本机有代理变量，curl 需 --noproxy '*'）
cd frontend && npm ci && npm run build && cd ..
RIA_REAL_MCP=0 LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none \
  RIA_DB_PATH=/tmp/ria_ui_smoke.db RIA_LOCATION_CACHE_PATH=/tmp/ria_ui_cache.json \
  RIA_PORT=8732 uv run python app.py &
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8732/api/v1/health
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8732/
# 验证后 kill 该进程并删除 /tmp/ria_ui_smoke.db /tmp/ria_ui_cache.json
# 浏览器 E2E + 视觉/动效门禁：cd frontend && npx playwright test

# 6) 全新 venv 复现（README 方式 A）
rm -rf /tmp/ria-t9-verify
uv venv /tmp/ria-t9-verify --python 3.12
uv pip install --python /tmp/ria-t9-verify/bin/python -r requirements-dev.txt
/tmp/ria-t9-verify/bin/python -m pytest -q
/tmp/ria-t9-verify/bin/python scripts/demo.py --db /tmp/ria_t9_demo.db --no-report
/tmp/ria-t9-verify/bin/python main.py
```

---

## 8. 验收结论

- **23 项未完成清单**：7、8、10–30 全部 **PASS**（无 N/A 项；真实 MCP 在线冒烟为可选、本轮不执行，已有 W1 探测与离线门禁证据）。
- **7 项基线**（1、2、3、4、5、6、9）：全部回归通过（`tests/unit/test_calc_legacy.py` + `tests/acceptance/test_baseline_regression.py` + `python3 main.py`）。
- **自动化测试**：`uv run python -m pytest -q` 全量全绿；`cd frontend && npm run typecheck && npm run test && npm run build` 全绿；`cd frontend && npx playwright test` 全绿；`bash scripts/smoke.sh` 6/6 PASS；全新 venv 与 FastAPI/SPA 启动复现通过。
- **缺陷**：**无未关闭缺陷**。D6（低，T6）已由 T6 修复并由 T9 复核关闭（原 xfail 用例已转 PASS，含对比报告禁用词 0 命中）；W3 的 R3/R4 修复（`COST_DEFAULTS_USED` 第 16 类风险、`defaults_used` 来源标注、界面规则表 `budget_over`）均已回归验证（§5.2）。
- **安全**：`.env` 未入库、凭证全仓 0 命中、`.env.example` 无真实值、异常/报告脱敏、mock 标识齐全。
- **最终判定**：**通过验收（G3 条件满足）**。

---

## 9. P0 决策链路升级补充验收（2027-01-02，`docs/plans/P0_DECISION_UPGRADE_PLAN.md`）

> 本改造在 `main@23ed5f3`（911 passed / 覆盖率 87% / smoke 6/6）基础上实施，未修改 `ria/contracts.py`；
> 新增/修改口径详见 `docs/MODEL.md`（§4.3/4.4/4.6/4.10/§7.1–7.3）与 `docs/notes/P0.md`。

### 9.1 指标验收（AC-1 ~ AC-14）

| 编号 | 验收项 | 验收标准（摘要） | 结果 | 自动化证据 |
|---|---|---|---|---|
| AC-1 | 多点位客流排序恢复（无倒挂） | `estimate_batch` 后 mall/community 均 `peer_relative`；`mall.relative_heat.base > community`、`mall.daily_customers.base > community`；相对热度 ∈ [0.55,1.85] | PASS | `tests/unit/test_revenue_peer_calibration.py::test_ac1_estimate_batch_peer_relative_restores_ordering`、`tests/acceptance/test_acceptance_p0_decision.py::test_ac1_ac2_peer_relative_ordering_and_area_normalization`；demo 实测 heat 1.256 vs 0.796、日客流 113.0 vs 76.1 |
| AC-2 | 围栏面积密度归一化 | 等密度 1000m 与 500m 围栏（原始指数差 4 倍）相对热度误差 < 1% | PASS | `test_ac2_area_normalization_equal_density_different_radius`、`test_ac1_ac2_...` |
| AC-3 | 单点防呆底线不退化 | 单点无参考店/锚点/对照点/行政区基准 → `uncalibrated`、`relative_heat.base=1.0` + 未校准警告 | PASS | 既有 `tests/unit/test_revenue_t2_fixtures.py` 全绿 + `test_ac3_...` |
| AC-4 | 餐饮价格区间桶解析与错配检测 | T2 夹具 `consumption_profile_key == dining_consumption_level` + 合法 `expected_dining_spend`；火锅 × 低消费快照触发 `PRICE_TIER_MISMATCH`；high/low 旧用例不变 | PASS | `tests/unit/test_revenue_fit.py`（24 条）、`tests/unit/test_report_decision_gate.py::test_price_tier_mismatch_triggered`、`test_acceptance_p0_decision.py::test_ac4_...`；既有 `test_revenue_adjustments.py` 全绿 |
| AC-5 | 客群 TGI 与时段错配识别（含防误判） | 低匹配客群 → `AUDIENCE_MISMATCH`；早餐×夜间高峰 → `TIME_SLOT_MISMATCH`；仅 17/18/19 夹具 → `insufficient_hours` 不误报 | PASS | `tests/unit/test_revenue_fit.py`、`tests/unit/test_report_decision_gate.py::test_audience_mismatch_triggered_high_and_medium` / `test_time_slot_mismatch_triggered_and_insufficient_not_triggered`、`test_ac5_...` |
| AC-6 | 供需分母竞争 + 同品牌蚕食预警 | 固定客流密度递增 → 竞争系数单调不增且 ≤1.0；高客流同密度惩罚更轻；500m 同品牌 → `SELF_CANNIBALIZATION(high)`；品牌「待定」不误报 | PASS | `tests/unit/test_revenue_competition_v2.py`（12 条）、`tests/acceptance/test_acceptance_p0_decision.py::test_ac6_...` |
| AC-7 | 逆向保本闭式解析解精度 | `max_affordable_rent` 代回 `compute()` 后静态回本与目标 T 偏差 < 0.01 月；免租不可回本 → `None` + 中文说明；60% 压力下现金存活月数与手工一致 | PASS | `tests/unit/test_report_reverse_stress.py`（19 条）、`test_acceptance_p0_decision.py::test_ac7_...` |
| AC-8 | 三层门禁与招商话术照妖镜 | 21 类风险码 100% 映射 `hard_kill/negotiable/verify_required`；招商宣称 > 模型高档 → `CLAIM_OVER_OPTIMISTIC` + 偏离倍数 + 隐含坪效；报告含三层门禁/逆向底线三数/招商核验且 UI 正常渲染 | PASS | `tests/unit/test_report_decision_gate.py`（9 条）、`tests/ui/test_ui_helpers.pyp0.py`、`tests/acceptance/test_acceptance_matrix.py`（29 项） |
| AC-9 | 禁用词零命中与非决策替代 | 新增文案与报告全文 `FORBIDDEN_ABSOLUTE_WORDS` 0 命中，保留「不构成投资建议」 | PASS | `tests/integration/test_pipeline.py`（含对比）禁用词扫描 + `test_report_decision_gate.py::test_report_integrates_...` + `test_acceptance_p0_decision.py::test_ac8_...` |
| AC-10 | 配置化与来源可追溯 | 新增阈值/系数全部来自 `config/category_profiles.yaml`、`config/profile_rules.yaml`、`ria/revenue/benchmarks.py`；新增假设均带 `SourceRef` | PASS | `tests/unit/test_revenue_fit.py::test_category_profiles_config_all_categories`、`test_acceptance_p0_decision.py::test_ac10_...`、`docs/MODEL.md` §4.10/§7/§8 |
| AC-11 | 离线安全与零凭证泄露 | 默认离线 0 外网 / 0 MCP 积分；安全验收全 PASS；`smoke.sh` 密钥扫描通过 | PASS | `tests/acceptance/test_acceptance_security.py`、`bash scripts/smoke.sh` 第 6 步（0 命中）、新增测试无网络调用 |
| AC-12 | 旧基线与全量回归 | `python3 main.py` 基线 0 偏差；原 911 条测试全通过（1 条按 P0-2 口径更新预期：`test_item18` 先验证桶画像优先再验证 high/low 分支）；新增 P0 测试 ≥60 条、总数 ≥970 | PASS | `.venv/bin/python -m pytest -q` → **1000 passed**（新增 P0 测试 89 条：unit 80 + acceptance 8 + UI 1）；`python3 main.py` 输出不变（305000 / 17150 / 17.7842566 / 101.14→102 / 54615.38 / 三情景） |
| AC-13 | 覆盖率达标 | `fit.py` / `reverse_stress.py` 行覆盖率 ≥90%；`ria/` 总体 ≥87% | PASS | `--cov=ria`：`ria/revenue/fit.py` **96%**、`ria/report/reverse_stress.py` **99%**、`TOTAL 88%` |
| AC-14 | 端到端冒烟与文档一致 | `bash scripts/smoke.sh` 6/6 PASS；`docs/MODEL.md`、`docs/DEMO.md` 与新口径/实测数字同步 | PASS | `bash scripts/smoke.sh` 6/6；`docs/MODEL.md` §4.3/4.4/4.6/4.10/§7.1–7.3；`docs/DEMO.md` §2.2/§3.2/§3.3 数字已刷新 + §8 P0 演示要点 |

### 9.2 实测命令与结果（2027-01-02，离线）

| 检查 | 命令 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | ✅ **1000 passed**（unit 872 · ui 39 · integration 20 · e2e 1 · acceptance 68） |
| 覆盖率 | `.venv/bin/python -m pytest -q --cov=ria --cov-report=term` | ✅ **TOTAL 88%**；`ria/revenue/fit.py` 96%、`ria/report/reverse_stress.py` 99%、`ria/revenue/model.py` 89% |
| 一键冒烟 | `bash scripts/smoke.sh` | ✅ **6/6 PASS**（环境 → pytest → main 基线 → demo → AppTest → 密钥扫描） |
| 旧基线 | `python3 main.py` | ✅ 输出不变（305000 / 81000 / 63850 / 17150 / 17.7842565598 / 保本 102 人·54615.38 元 / 超支 5000） |
| 离线演示 | `.venv/bin/python scripts/demo.py --no-report` | ✅ 退出码 0；输出含 `estimate_batch` 多点位对比（peer_relative 1.256 vs 0.796）、位置特征诊断、三层门禁、逆向底线（最高可承受月租金 4,891.97 元/月等）、招商口径核验（3.216/2.241 倍 → CLAIM_OVER_OPTIMISTIC） |
| 2026-12-29 旧验收 | `docs/ACCEPTANCE.md` §4 23 项矩阵 | ✅ 保持 PASS（P0 改造未改动既有清单功能，只升级口径并新增 5 类风险码/门禁/逆向求解） |

### 9.3 P0 设计选项落地（对应计划 §6 三个待确认项）

1. **客群匹配系数默认行为**：采用保守方案——`extra["audience_fit"]` 输出独立评分 + `AUDIENCE_MISMATCH` 风险，
   `enable_audience_adjustment` 默认 **False（仅诊断提示）**；显式设 `params.extras["revenue_model"]["enable_audience_adjustment"]=True`
   时以 [0.90, 1.10] 温和系数乘入日客流（已有单测固化 `applied=True` 分支）。原因：保持既有 911 条基线测试的精确数值不动，诊断与修正分离更透明。
2. **行政区基准开关**：`RIA_LOCATION_DISTRICT_BASELINE` 默认关闭（不额外消耗 MCP 积分）；设 `1` 时 mock 附带示例基准 / 真实 MCP 调用 `amap_gapi_month_adcode_flow_insight`（缓存 + 额度保护）；多候选点对比默认走免费 `peer_relative`。
3. **P1**：本轮仅落地 P0（Wave A→B→C）；P1 规划文档未创建，待 P0 复核后再决定。


---

## 10. P1 决策链路升级补充验收（2027-01-02，`docs/plans/P1_DECISION_UPGRADE_PLAN.md`）

> 本改造在 P0 复核后基线（`main@f70cda6`，1005 passed / 覆盖率 88% / smoke 6/6）基础上实施；
> 未修改 `ria/contracts.py`（新增信息全部落在既有 `extra` / `extras` / `meta`），
> 未新增任何第三方依赖（蒙特卡洛与时间轴纯标准库实现）；口径详见 `docs/MODEL.md`（§4.3/§4.11/§4.12/§7.4–7.5/§8/§9）与 `docs/notes/P1.md`。

### 10.1 指标验收（P1-AC-1 ~ P1-AC-13）

| 编号 | 验收项 | 量化通过标准 | 结果 | 自动化证据 |
|---|---|---|---|---|
| P1-AC-1 | 双渠道成本精准联动 | 开启 `channel_model`（外卖占比 40%/佣金 20%/包材 1.5 元/单）：① 平台佣金 = 外卖营收 × 20%（不乘堂食营收）；② 包材 = `monthly_packaging + 外卖月单量 × 1.5`；③ 未开启时与 P0/旧基线偏差 = 0 | PASS | `tests/unit/test_calc_channel_ue.py`、`tests/unit/test_revenue_channels.py`、`tests/acceptance/test_acceptance_p1_decision.py::test_p1_ac1_...`；demo 第 6 步：佣金 3,964.13 元 = 外卖月营收 19,820.67 × 20% |
| P1-AC-2 | 骑行可达圈驱动外卖与产能封顶 | ① 骑行 10 分钟面积越大 → 外卖可达修正单调不减（[0.85,1.15]）；② 30㎡ 奶茶店超高客流（> Q_max=120）触发 `CAPACITY_EXCEEDED`，`cap_at_capacity=True` 后三档日客流被截断至 Q_max 并写入 warnings/assumptions | PASS | `tests/unit/test_revenue_channels.py`、`test_calc_channel_ue.py`、`test_report_p1_risks.py`、`test_acceptance_p1_decision.py::test_p1_ac2_...` |
| P1-AC-3 | 淡旺季系数均值守恒与开业月敏感性 | ① 7 个品类 12 月季节系数均值与 1.0 误差 < 1e-4；② 奶茶店 11 月开业叠加 3 个月爬坡的 `peak_operating_deficit` > 4 月开业；③ 缺口 > 流动资金 → `SEASONAL_CASH_CRUNCH` | PASS | `tests/unit/test_calc_cashflow.py`、`test_report_p1_risks.py`、`test_acceptance_p1_decision.py::test_p1_ac3_...`；demo 11 月开业缺口 28,859.45 元 > 流动资金 0 → 触发 |
| P1-AC-4 | 蒙特卡洛确定性/性能/单调性/风险阈值 | ① 同输入同 seed 两次 2,000 次模拟逐位一致；② 单次 2,000 次耗时 < 150ms（实测约 20ms，目标 < 80ms）；③ `p10 ≤ p50 ≤ p90` 且 `0 ≤ prob ≤ 1`；④ 降租金/提客流后首年亏损概率单调不升；⑤ 首年亏损概率 25%/40% → `HIGH_LOSS_PROBABILITY` medium/high（≥30%/50% → `CASH_CRUNCH_PROB_HIGH` medium/high） | PASS | `tests/unit/test_calc_montecarlo.py`、`test_report_p1_risks.py`、`test_acceptance_p1_decision.py::test_p1_ac4_...` |
| P1-AC-5 | 实地踩点一票否决红线 | 物业任一核心必检项（消防/重油烟排烟等）标记为不可整改 → `PROPERTY_COMPLIANCE_BLOCK(high)` → 三层门禁强制 `red_blocked`（🔴 红线拦截），不因租金低/营收高绕过 | PASS | `tests/unit/test_revenue_field_audit.py`、`test_report_p1_risks.py`、`test_acceptance_p1_decision.py::test_p1_ac5_...` |
| P1-AC-6 | 实地客流漏斗与竞品小票校准 | ① 过路客流+曝光评分 → `calibration="field_audit"`、不再触发 `LOCATION_UNCALIBRATED`、日客流区间符合漏斗公式误差 < 0.5 人/日；② 优先级 `reference_store > field_audit > category_benchmark > peer_relative > district_relative > uncalibrated`；③ 实地数据来源 `kind="user"` | PASS | `tests/unit/test_revenue_field_audit.py`、`test_acceptance_p1_decision.py::test_p1_ac6_...`；demo 第 7 步：4,200 × 10% × 1.0637 × 18% = 80.42 人/日（误差 0） |
| P1-AC-7 | 26 类风险码全覆盖映射 | `RISK_CODES` 26 类，`classify_risk_tiers` 100% 映射 `hard_kill / negotiable / verify_required`，`unmapped == 0`；5 个新码 high/medium 分流正确 | PASS | `tests/unit/test_report_p1_risks.py::test_p1_all_26_...`、`test_report_decision_gate.py`、`test_acceptance_p1_decision.py::test_p1_ac7_...` |
| P1-AC-8 | UI 与 Demo 端到端闭环 | ① 位置视图实地踩点表单可录入并流转至测算与报告；② 测算页可切换双渠道/季节性并展示蒙特卡洛概率分布图与关键分位；③ demo 展示线上初筛 vs 实地踩点校准及概率压力指标 | PASS | `tests/ui/test_ui_helpers.pyp1.py`（1 条 AppTest 全链路）、`test_acceptance_p1_decision.py::test_p1_ac8_...`、`scripts/demo.py` 第 6/7 步（exit 0） |
| P1-AC-9 | 零新增第三方依赖 | `pyproject.toml` / `requirements.txt` 运行依赖清单不变（无 numpy/scipy）；纯标准库实现；`test_item26_*` PASS | PASS | `tests/acceptance/test_acceptance_docs.py::test_item26_...`（由 P1-AC-9 复验调用）、`test_acceptance_p1_decision.py::test_p1_ac9_...` |
| P1-AC-10 | 禁用词零命中与概率口径透明 | 新增报告段落（双渠道/淡旺季/蒙特卡洛/实地踩点）禁用词 0 命中；保留「不构成投资建议」与「模拟概率基于所设输入分布假设…不是真实发生概率」；所有新增系数/阈值来自 YAML 并挂 `SourceRef` | PASS | `tests/unit/test_report_p1_risks.py`、`test_acceptance_p1_decision.py::test_p1_ac10_...`（含 `report.sources` note 扫描 0 命中） |
| P1-AC-11 | 全量测试与旧基线回归 | `python3 main.py` 旧基线 0 偏差；原有 1005 条测试全部通过（0 xfailed）；新增 P1 测试 ≥75 条（总数 ≥1080） | PASS | `python3 main.py` 基线不变；`.venv/bin/python -m pytest -q` → **1112 passed**（新增 P1 107 条：unit 93 + UI 1 + acceptance 13；分层 unit 970 · ui 40 · integration 20 · e2e 1 · acceptance 81） |
| P1-AC-12 | 代码覆盖率 | 新增核心模块 `channels.py` / `field_audit.py` / `cashflow.py` / `montecarlo.py` ≥ 90%；`ria/` 总覆盖率 ≥ 88% | PASS | `--cov=ria --cov-report=term-missing`：`channels.py` **99%**、`field_audit.py` **99%**、`cashflow.py` **92%**、`montecarlo.py` **97%**；**TOTAL 88%** |
| P1-AC-13 | 一键离线冒烟与文档同步 | `bash scripts/smoke.sh` 6/6 PASS；离线 0 外网 / 0 MCP 积分；`docs/MODEL.md`、`docs/DEMO.md`、`docs/ARCHITECTURE.md` 与 `README.md` 同步 | PASS | `bash scripts/smoke.sh` 6/6；`test_acceptance_p1_decision.py::test_p1_ac13_...`（文档关键词与 §10 校验） |

### 10.2 实测命令与结果（2027-01-02，离线）

| 检查 | 命令 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | ✅ **1112 passed**（unit 970 · ui 40 · integration 20 · e2e 1 · acceptance 81；0 failed / 0 xfailed，约 22s） |
| 覆盖率 | `.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing` | ✅ **TOTAL 88%**；`ria/revenue/channels.py` 99%、`ria/revenue/field_audit.py` 99%、`ria/calc/cashflow.py` 92%、`ria/calc/montecarlo.py` 97%、`ria/report/risks.py` 88%、`ria/report/builder.py` 87%、`ria/revenue/model.py` 90% |
| 一键冒烟 | `bash scripts/smoke.sh` | ✅ **6/6 PASS**（环境 → pytest → main 基线 → demo → AppTest → 密钥扫描） |
| 旧基线 | `python3 main.py` | ✅ 输出不变（305000 / 81000 / 63850 / 17150 / 17.78 月 / 保本 101.14→102 人·54615.38 元 / 超支 5000） |
| 离线演示 | `.venv/bin/python scripts/demo.py --no-report` | ✅ 退出码 0；第 6 步双渠道（佣金=外卖营收×20%）、淡旺季（11 月开业缺口 28,859.45 元）、蒙特卡洛（首年亏损概率 27.8%、击穿概率 100%）；第 7 步线上未校准 vs `field_audit` 对比（80.42 人/日、不再触发 `LOCATION_UNCALIBRATED`） |
| 2026-12-29 / 2027-01-02 既有验收 | `docs/ACCEPTANCE.md` §4（23 项）+ §9（P0 AC-1~AC-14） | ✅ 保持 PASS（确定性财务数值与 P0 基线数字不变；风险清单新增 P1 5 类码，`RISK_CODES` 21→26 已同步验收断言） |

### 10.3 P1 设计选项落地（对应计划 §7 三个轻量选项）

1. **蒙特卡洛默认触发方式**：报告生成与界面测算页默认开启（`monte_carlo.enabled_default=true`，2,000 次 / seed 20270102，
   纯标准库约 20ms）；`params.extras["monte_carlo"]["enabled"]=False` 可关闭。低层 `evaluate_risks()` 默认不隐式跑模拟，
   仅在显式传入 `monte_carlo=结果` 或 `params.extras["monte_carlo"]["enabled"]=True` 时计算概率风险——既满足报告/界面默认开启，
   也保持既有 1005 条测试与演示案例的 P0 确定性口径/风险清单逐项不变。
2. **产能上限默认行为**：默认开启「诊断 + `CAPACITY_EXCEEDED` 预警」，是否自动截断营收由 `channel_model.cap_at_capacity` 控制
   （界面「启用产能上限封顶」勾选，默认 False）；勾选 True 时三档日客流截断至 `Q_max` 并写入 warnings/assumptions。
3. **双渠道默认行为**：默认 `channel_model.enabled=False`（不改 P0 数字）；界面/演示一键开启（套用模板仅预填参考外卖占比与包材单价，
   品类默认值来自 `config/category_profiles.yaml::channel_defaults`）；骑行可达圈 mock 夹具默认提供，真实 MCP 仍只在
   `RIA_LOCATION_REACH_MODES` 包含 `bike` 时查询（不强制增加 MCP 调用/积分）。

### 10.4 有意变更的既有验收断言（P1 口径升级）

- `tests/unit/test_report_decision_gate.py` 与 `tests/acceptance/test_acceptance_p0_decision.py` 中 `RISK_CODES` 数量断言
  21 → **26**（P1 新增 5 类风险码，P1-AC-7 要求 26 类全覆盖；映射/门禁断言原样保留）。
- 其余 1005 条既有测试未改动即全部通过；旧 API（`main.py` / `test_calc_legacy.py`）数值 0 偏差。

---

## 11. P2 决策链路升级补充验收（2027-01-02，`docs/plans/P2_DECISION_UPGRADE_PLAN.md`）

> 前置基线：P0+P1 及复核补丁 `main@d9e4ea5`（1123 passed / 覆盖率 88% / smoke 6/6）。
> P2 全程 **未修改 `ria/contracts.py`**、**未新增任何第三方依赖**（NPV/IRR/帕累托/归因/经验贝叶斯均纯标准库 `math`），
> 并保持 `ria/plans/` 不 import `ria.revenue / ria.report / ria.calc`、`ria/ui/` 不直连 SQLite/不发网络请求、`build_report` 冻结签名不变
> （新增排序/复盘通过 `PlanVersion.extra` 传递）。口径详见 `docs/MODEL.md` §4.13–4.15 与 `docs/notes/P2.md`。

### 11.1 指标验收（P2-AC-1 ~ P2-AC-13）

| 编号 | 验收项 | 量化通过标准 | 结果 | 自动化证据 |
|---|---|---|---|---|
| P2-AC-1 | 门禁优先排序与帕累托前沿正确性 | ① 红线拦截高收益点位严格排在无红线点位之后；② conservative/balanced/aggressive 权重之和 = 1.0 ±1e-6，保守模式下低亏损概率优势 > 进取模式；③ 帕累托前沿精确满足严格支配关系（无被支配点混入、无前沿点漏判）；④ 同输入 100% 复现 | PASS | `tests/unit/test_report_ranking.py`（16 条）、`tests/acceptance/test_acceptance_p2_decision.py::test_p2_ac1_...`；demo 第 8 步：三候选门禁优先 + 谈判筹码（月租金需下调约 608 元/个月，最高可承受 4,891.97 元/月） |
| P2-AC-2 | 租约递增、免租期与商场抽点保底精度 | ① 装修 2 月+免租 1 月 → `pre_open_rent_burn == 1 × monthly_rent`；免租 3 月+装修 1 月 → 前 2 个经营月基本租金 0；② 年递增 6% 下第 2 年 = `r0×1.06`、第 3 年 = `r0×1.06²`；③ 抽成取高 `max(固定租金, 营收×抽成率)` 精确计提；④ 租期 24 个月 vs 回本 >24 个月 → `lease_coverage_ratio < 1.0` 且 `LEASE_SHORTER_THAN_PAYBACK(high)` 入 🔴 红线 | PASS | `tests/unit/test_calc_lifecycle.py`（18 条）、`tests/unit/test_report_p2_risks.py`（11 条）、`test_acceptance_p2_decision.py::test_p2_ac2_...`；demo 第 9 步：空烧 ¥5,500、真实回本 39.84 月、覆盖比 0.90 |
| P2-AC-3 | 纯标准库 NPV / IRR 数值准确性 | ① NPV 与逐月手算 `Σ CF_t/(1+r_m)^t` 误差 < 0.01 元；② IRR 代回折现公式 `|NPV(IRR)| < 1e-4 × I0`；③ 全负/无实根安全返回 `None` 不抛异常；④ 未启用合同扩展时旧基线 0 偏差 | PASS | `tests/unit/test_calc_lifecycle.py`、`test_acceptance_p2_decision.py::test_p2_ac3_...`；demo 第 9 步：NPV ¥-17,877、年化 IRR 2.7%（无新依赖） |
| P2-AC-4 | 30 类风险码全覆盖映射 | `RISK_CODES` 30 类（P0 21 + P1 5 + P2 4），`classify_risk_tiers` 100% 映射三层门禁 `unmapped == 0`；4 个新码 high→红线 / medium→可谈判 | PASS | `tests/unit/test_report_p2_risks.py`、`tests/unit/test_report_decision_gate.py`、`test_acceptance_p2_decision.py::test_p2_ac4_...` |
| P2-AC-5 | 投后实绩 SQLite 持久化与向后兼容 | ① `store_actuals` 幂等建表，不破坏既有 plans/versions/confirmations；② 同 `(version_id, month)` 重复录入中文拒绝、`replace=True` 受控更新；③ 删除方案级联清理实绩；非法字段中文 `RiaValidationError` | PASS | `tests/unit/test_plans_actuals.py`（9 条）、`test_acceptance_p2_decision.py::test_p2_ac5_...` |
| P2-AC-6 | 四维利润偏差归因闭合性与贝叶斯自校准 | ① 四维 + 结构项 + 闭合项恒等于实绩-预测净利，残差 < 0.01 元；② n=1 偏移 < n=12 且夹紧 [0.60,1.50]；③ `actual_to_reference_store()` 生成的 `ReferenceStore` 直接传入 `estimate()` 走 `reference_store` 最高校准级；④ 未确认不生效（`applied=False / effective_factor=1.0 / persisted=False`） | PASS | `tests/unit/test_revenue_calibration_feedback.py`（15 条）、`test_acceptance_p2_decision.py::test_p2_ac6_...`；demo 第 10 步：残差 0.000000、经验贝叶斯建议系数 0.9767（未确认）、反哺后 `reference_store` 校准 |
| P2-AC-7 | 分层依赖静态校验 | `ria/plans/` 不 import `ria.revenue/report/calc`；`ria/ui/` 不直连 SQLite、不发网络请求；`ria/contracts.py` 0 改动 | PASS | `tests/acceptance/test_acceptance_p2_decision.py::test_p2_ac7_...`（AST 扫描 + `git diff HEAD -- ria/contracts.py` 空输出） |
| P2-AC-8 | UI 与 Demo 端到端闭环 | ① 测算页可勾选多候选点一键排序并展示帕累托图 + 可配置租约递增/免租期展示 NPV/IRR；② 版本历史页可录入月度实绩、查看四维归因瀑布图并一键转参考店；③ demo 完整演示 P2 三大能力（离线退出码 0） | PASS | `tests/ui/test_ui_helpers.pyp2.py`（2 条 AppTest：合同面板/批量筛选/报告透出；实绩录入/3 条阈值确认/一键转参考店/删除）、`test_acceptance_p2_decision.py::test_p2_ac8_...`、`scripts/demo.py`（12 步，`--no-report` 退出码 0） |
| P2-AC-9 | 零新增第三方依赖 | `pyproject.toml` / `requirements.txt` 无 numpy/scipy/statsmodels；3 个 P2 新模块不 import 第三方重依赖；`test_item26_*` PASS | PASS | `test_acceptance_p2_decision.py::test_p2_ac9_...`（AST 导入扫描）、`tests/acceptance/test_acceptance_docs.py` item26 PASS；`uv.lock` 未变（47 包） |
| P2-AC-10 | 禁用词零命中与非决策替代 | 新增报告段落（排序/合同/投后复盘）`FORBIDDEN_ABSOLUTE_WORDS` 命中数 = 0；不替用户拍板；固定保留「不构成投资建议」与 `SourceRef` / 假设来源；排序/disclaimer 条件式表述 | PASS | `tests/unit/test_report_ranking.py`、`test_report_p2_risks.py`、`test_acceptance_p2_decision.py::test_p2_ac10_...`（扫描 markdown/summary/disclaimer/risks/assumptions/sources note 全部 0 命中） |
| P2-AC-11 | 全量测试与旧基线回归 | `python3 main.py` 旧基线 0 偏差；既有 1123 条测试全部通过（0 xfailed）；新增 P2 测试 ≥75 条、总用例 ≥1198 | PASS | `main.py` 输出不变（305000 / 81000 / 63850 / 17150 / 17.78 / 101.14→102 / 54615.38）；`.venv/bin/python -m pytest -q` → **1208 passed**（新增 P2 **85 条**：unit 69 + UI 2 + acceptance 13 + 既有测试适配；总用例 1208 ≥ 1198） |
| P2-AC-12 | 代码覆盖率 | `lifecycle.py` / `ranking.py` / `calibration_feedback.py` ≥90%；`ria/` 总覆盖率 ≥88% | PASS | `--cov=ria --cov-report=term-missing`：`ranking.py` **95%**、`calibration_feedback.py` **96%**、`lifecycle.py` **91%**；**TOTAL 89%** |
| P2-AC-13 | 一键离线冒烟与文档同步 | `bash scripts/smoke.sh` 6/6 PASS；离线 0 外网/0 MCP 积分；`MODEL / DEMO / ARCHITECTURE / ACCEPTANCE / README / TESTING` 与 `docs/notes/P2.md` 同步 | PASS | `bash scripts/smoke.sh` → 6/6 PASS；`test_acceptance_p2_decision.py::test_p2_ac13_...`（文档关键词与 §11 校验） |

### 11.2 实测命令与结果（2027-01-02，离线）

| 检查 | 命令 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | ✅ **1208 passed**（unit 1050 · ui 43 · integration 20 · e2e 1 · acceptance 94；0 failed / 0 xfailed，约 34s） |
| 覆盖率 | `.venv/bin/python -m pytest -q --cov=ria --cov-report=term-missing` | ✅ **TOTAL 89%**（16,079 statements / 6,520 branches）；`ria/report/ranking.py` **95%**、`ria/revenue/calibration_feedback.py` **96%**、`ria/calc/lifecycle.py` **91%**、`ria/report/risks.py` 88%、`ria/report/builder.py` 87%、`ria/revenue/model.py` 90% |
| 一键冒烟 | `bash scripts/smoke.sh` | ✅ **6/6 PASS**（环境 → pytest → main 基线 → demo → AppTest → 密钥扫描） |
| 旧基线 | `python3 main.py` | ✅ 输出不变（305000 / 81000 / 63850 / 17150 / 17.78 / 101.14→102 / 54615.38 / 超支 5000） |
| 离线演示 | `.venv/bin/python scripts/demo.py --no-report` | ✅ 退出码 0；12 步；第 8 步 P2-1 排序/帕累托/谈判筹码、第 9 步 P2-2 合同生命周期（NPV/IRR/覆盖比/4 类风险码）、第 10 步 P2-3 投后实绩四维归因（残差 0.000000）/贝叶斯建议 0.9767（未确认）/实绩转参考店反哺 `reference_store` |
| 2026-12-29 ~ 2027-01-02 既有验收 | `docs/ACCEPTANCE.md` §4（23 项）+ §9（P0）+ §10（P1） | ✅ 保持 PASS（P0/P1 数值与基线不变；风险库 26 → 30 已同步测试计数断言；`build_report` 冻结签名保持 4 参数） |
| 前端健康检查（可选） | `uv run python app.py` + `curl --noproxy '*' http://127.0.0.1:8599/_stcore/health` | 记录见 P1/P0 流程；本轮 AppTest 全链路覆盖（`tests/ui` 43 passed） |

### 11.3 P2 设计选项落地（对应计划 §7 三个轻量选项）

1. **租约与加盟合同模块默认关闭**：仅当展开界面「租约与加盟合同生命周期（P2-2）」启用或显式传入 `params.extras["lease_contract"]` / `["franchise_contract"]`（`enabled != false`）时触发；
   未启用时 `simulate_lifecycle_cashflow` 返回 `enabled=False`，P0/P1 旧测试、旧报告与 `main.py` 基线 0 偏差；界面折叠面板预填 36 个月租期、装修 2 月、免租 1 月、5% 年递增等行业参考（`config/contract_rules.yaml::ui_defaults`）。
2. **多候选点位批量筛选上限与缓存复用**：`ria/ui/flows.py::screen_sites` 支持 2–10 个候选点（配置在 `site_ranking.batch`，越界抛中文 `RiaValidationError`）；
   界面批量筛选默认复用已缓存/示例 mock 快照；真实 MCP 模式仅使用已缓存快照，缺失时中文提示先查询，**不自动追加调用/积分**；mock 模式 0 网络/0 积分。
3. **投后实绩自校准默认生效门槛**：单店实绩转 `ReferenceStore` 设为 1 个月稳态实绩即可手工一键转化（版本历史页按钮，用户显式点击后写回 `calc_ref_*`）；
   同品类经验贝叶斯全局建议需累计 ≥3 条有效实绩（`calibration_feedback.min_records_for_suggestion=3`）才展示建议/确认控件，
   默认 `applied=False / effective_factor=1.0 / persisted=False`，必须显式确认，且不改写任何 YAML 配置。

### 11.4 有意变更的既有断言与兼容性说明

- `tests/unit/test_report_decision_gate.py` / `test_report_p1_risks.py` / `test_acceptance_p0_decision.py` / `test_acceptance_p1_decision.py` 中 `RISK_CODES` 数量断言 26 → **30**（P2 新增 4 类；原映射/门禁断言保留）。
- `build_report` 保持冻结签名 `(version, calc, revenue=None, comparisons=None)`：P2 的 `site_ranking` / `actuals_review` 通过 `PlanVersion.extra` 传递（`flows.build_report_for_version` 负责组装），
  旧契约测试（`tests/integration/test_contracts_services.py` 等）未改动即通过；多版本对比 ≥2 个带 `site_name` 元数据的列会自动生成简化排序章节（旧样例对比无该元数据，不改变旧章节列表）。
- 其余 1123 条 P2 前既有测试未改动即全部通过；旧 API（`main.py` / `test_calc_legacy.py`）数值 0 偏差。


---

## 12. 前端换栈验收（F0–F11，2027-01）

> 目标：彻底退役旧 Streamlit 前端，交付**独立 Web 前端（React 19 + TypeScript 5 + Vite 6）+ Python API（FastAPI + Uvicorn + Pydantic v2）**，
> 保持核心领域层与冻结契约零改动、旧基线 0 漂移、确认门禁与合规口径零退化。

### 12.1 架构与红线

| 检查项 | 结果 | 证据 |
|---|---|---|
| 核心领域层不改写 | PASS | `git diff HEAD -- ria/contracts.py` 为空；`ria/{calc,revenue,report,plans,location,agent,scenarios}` 零业务改动 |
| 纯 Python 编排保留 | PASS | `ria/ui/flows.py`、`ria/ui/display.py` 零改动并被 `ria/api/*` 与单元测试复用 |
| 旧栈彻底退役 | PASS | `import streamlit` 报 `ModuleNotFoundError`；`pyproject.toml` / `uv.lock` / `requirements*.txt` 无 streamlit / pandas / plotly；旧视图与旧 AppTest 已删除 |
| 单命令托管 | PASS | `uv run python app.py` 启动 Uvicorn + FastAPI，`GET /api/v1/health` 200、`GET /` 返回 `frontend/dist/index.html`（FastAPI 静态/SPA fallback） |
| 依赖安全 | PASS | 无 numpy / scipy / statsmodels；`.env` 不入库，`scripts/smoke.sh` 步骤 6 密钥扫描 0 命中 |
| 契约冻结 | PASS | `ria/api/schemas.py` ↔ `frontend/src/types/api.ts` 一一对应；错误统一 `{error:{code,message,hint,field}}`（422/404/503/409） |

### 12.2 功能与体验验收（5 视图 + P0/P1/P2）

| 验收项 | 结果 | 证据 |
|---|---|---|
| 01 对话开户（光感 Hero + 槽位确认门禁 + 快速体验） | PASS | `frontend/src/views/dialogue/**`；`dialogue.test.tsx`；Playwright `full-flow.spec.ts` |
| 02 点位与位置数据（mock/MCP、4 分段、P1-3 实地踩点硬伤拦截） | PASS | `frontend/src/views/location/**`；`location.test.tsx`；Playwright `p0-p1-p2.spec.ts` |
| 03 测算与方案对比（Sticky KPI、300ms 防抖重算、4 子 Tab、P0/P1/P2、批量筛选与版本对比） | PASS | `frontend/src/views/calc/**`；`calc.test.tsx`；Playwright `p0-p1-p2.spec.ts` |
| 04 报告（Scroll-Spy 目录、全章节、合规徽标、中文 Markdown 真实下载） | PASS | `frontend/src/views/report/**`；`report.test.tsx`；Playwright `full-flow.spec.ts` 验证 `suggestedFilename` 与下载正文 |
| 05 版本历史（谱系时间轴、确认/应用/回退、409 拦截、P2-3 实绩与四维瀑布、转参考店） | PASS | `frontend/src/views/history/**`；`history.test.tsx`；Playwright `p0-p1-p2.spec.ts` |
| 11 个自研纯 SVG 中文动效图表 | PASS | `frontend/src/components/charts/**`；`chartUtils.ts` 零重依赖；57 条图表单测；空态/负值/全零边界 |
| 确认门禁 / 合规文案 / 报告禁词 | PASS | 后端 `409 CONFIRMATION_REQUIRED` + 未确认槽位不进入方案；页脚/报告固定「示例数据」「指数不是人数」「不构成投资建议」；报告 `FORBIDDEN_ABSOLUTE_WORDS` 0 命中 |

### 12.3 自动化测试与验收门禁

| 门禁 | 命令 | 实测结果 |
|---|---|---|
| 后端与领域测试 | `uv run python -m pytest tests/unit tests/integration tests/api tests/ui/test_ui_helpers.py -q` | 全绿（含 API 路由契约、P0/P1/P2、确认门禁 409、重复实绩 409、503 切回 mock） |
| 全量 pytest（含验收） | `uv run python -m pytest -q` | 全绿（含 `tests/e2e` 真实 FastAPI HTTP 全流程、验收矩阵、文档/依赖自检） |
| 前端类型检查 + Vitest | `cd frontend && npm run typecheck && npm run test` | 0 错误；15 个测试文件全部通过 |
| 生产构建（构建产物） | `cd frontend && npm run build` | 构建成功，生成 `frontend/dist/`；首屏 JS gzip 约 166KB（< 200KB 预算），无 CDN/外链字体 |
| Playwright E2E | `cd frontend && npx playwright test` | `full-flow` / `p0-p1-p2` / `errors` / `visual-motion-gates` 全绿 |
| SKILL.md §9 视觉/动效门禁 | `visual-motion-gates.spec.ts` | 1440×900 与 390×844 全 5 视图 0 横向溢出、0 console error、0 pageerror、0 外网请求；截图存证于 `frontend/test-results/screenshots/`；`prefers-reduced-motion: reduce` 下 `[data-reveal]` 全部 opacity==1；键盘 Tab/Enter/Escape 可达；首屏 JS gzip < 200KB |
| 一键冒烟 | `bash scripts/smoke.sh` | **6/6 PASS**（环境 → 全量 pytest → `main.py` 旧基线 → `demo.py --no-report` → 前端构建 + FastAPI/SPA + Playwright 无头冒烟 → 密钥扫描） |
| 旧基线 0 漂移 | `python3 main.py` | 初始投入 305000 / 月营收 81000 / 成本 63850 / 净利 17150 / 回本 17.784256… / 保本 101.14→102 / 月保本营收 54615.38 |
| 交接记录 | `docs/notes/F0.md … F11.md` | 每个任务均记录完成项、改动文件、验证命令/结果与遗留问题 |

### 12.4 验收结论

- 前端换栈后 5 个主视图与基线 + P0 + P1 + P2 全部能力对齐，真实浏览器端到端闭环通过；`ria/contracts.py` 与旧基线 0 改动；
- 构建产物、动效/无障碍（reduced-motion）、移动端布局、离线 0 外网请求、首屏 JS gzip 性能门禁全部 PASS；
- 缺陷：无未关闭阻塞缺陷；后续可选增强（如更多图表交互细节）不阻塞交付。
