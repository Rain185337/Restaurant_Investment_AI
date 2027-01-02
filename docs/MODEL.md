# 模型与参数口径说明（MODEL）

> 适用范围：本文件汇总 **T1 计算引擎、T3 位置→经营模型与场景模板、T6 画像规则/风险/报告** 的最终口径，
> 与代码逐项对应（每条公式/数字后的括号给出 `文件::函数` 或配置键作为出处）。
> 配套文档：`docs/ARCHITECTURE.md`（模块与数据流）、`docs/DEMO.md`（演示脚本）、`docs/FIXTURES.md`（数据来源）、
> 交接记录 `docs/notes/T1.md`、`T3.md`、`T6.md`。
>
> ⚠️ 全局免责：本模型用于「把假设算清楚、把不确定性摆出来」，**不保证收益、不预测真实经营结果、不构成投资建议**。
> 所有金额单位为人民币元；比率为 0~1 的小数（展示时转百分比）；时间单位为月（标明"人/日""天/月"者除外）。
> 位置数据中的「指数」一律是**相对指数**，**不是人数**；月级/月均数据**不是实时数据**。

---

## 1. 常量、文件与符号索引

| 内容 | 出处（文件::函数/常量） |
|---|---|
| 成本参数容器 `CostParams`（41+ 字段、默认值、`to_dict/from_dict`） | `ria/contracts.py::CostParams`、`COST_PARAM_GROUPS`、`COST_PARAM_LABELS` |
| 旧 API 基线参数 | `ria/calc/defaults.py::make_legacy_params` |
| 成本项参考区间/来源/默认值 | `config/cost_defaults.yaml` → `ria/calc/defaults.py::param_defaults / cost_item_spec / cost_item_source` |
| 初始投入明细 | `ria/calc/engine.py::_initial_amounts`、`_build_initial_items` |
| 月度固定/比例成本 | `ria/calc/engine.py::_fixed_costs`、`_build_monthly_items` |
| 折旧摊销 | `ria/calc/engine.py::_resolve_asset_keys`、`compute`（`asset_base / depreciation_months`） |
| 爬坡期 | `ria/calc/engine.py::_resolve_ramp` |
| 静态/累计回本 | `ria/calc/engine.py::_static_payback`、`_cumulative_payback`、`_payback_note` |
| 完整口径保本 | `ria/calc/engine.py::_break_even` |
| 三情景 | `ria/calc/engine.py::_scenarios`、`SCENARIO_LABELS` |
| 多因素敏感性/龙卷风 | `ria/calc/engine.py::_FACTOR_SPECS`、`_sensitivity_and_tornado` |
| 校验与业务提示 | `ria/calc/validation.py::validate_params`（可选 `allow_zero_order_value`）、`revenue_inputs_order_value_is_valid`、`validate_revenue_inputs`、`param_warnings` |
| 参数来源标注（`defaults_used`） | `ria/calc/engine.py::_defaults_used`、`_item_source`、`USER_PARAMS_LABEL`、`DEFAULTS_USED_SOURCE_LABEL` |
| 服务入口 `compute()` | `ria/calc/engine.py::compute` |
| 位置→营收模型 `estimate()` | `ria/revenue/model.py::estimate` 及 `_compute_*` 内部函数 |
| P0-1 相对校准（面积密度 / peer / district）与批量入口 | `ria/revenue/model.py::_compute_scope_area_km2`、`_compute_site_density`、`_peer_calibration`、`_district_calibration`、`estimate_batch`；`ria/location/provider.py::district_traffic_baseline`（`RIA_LOCATION_DISTRICT_BASELINE=1` 才自动附带） |
| P0-2 价格区间桶 / 客群匹配 / 时段对齐 | `ria/revenue/fit.py`（`evaluate_audience_fit`、`evaluate_time_slot_fit`、`compute_price_bucket_profile`、`evaluate_price_tier_fit`）、`config/category_profiles.yaml`、`ria/revenue/model.py::_compute_consumption_profile` |
| P0-3 供需分母竞争 / 同品牌蚕食 | `ria/revenue/model.py::_compute_competition`（`demand_support` / `effective_load` / 集聚阶段）、`_compute_self_cannibalization` |
| P0-4 三层门禁 / 逆向保本 / 招商核验 | `ria/report/risks.py::classify_risk_tiers`、`RISK_CODES`；`ria/report/reverse_stress.py::evaluate_reverse_stress / max_affordable_rent / cash_runway_under_stress / evaluate_franchise_claim`；`config/profile_rules.yaml::risk_tiers / reverse_stress / franchise_claim` |
| P1-1 双渠道 / 产能上限 / 季节系数 | `ria/revenue/channels.py`（`evaluate_channels`、`evaluate_capacity`、`compute_capacity_limit`、`compute_bike_reach_factor`、`channel_calc_payload`）、`config/category_profiles.yaml`（`channel_defaults` / `capacity` / `seasonality_curve`）、`ria/calc/engine.py::_channel_cost_context` |
| P1-1 淡旺季 + 爬坡现金流时间轴 | `ria/calc/cashflow.py::simulate_cashflow_timeline`、`validate_seasonality_curve` |
| P1-2 蒙特卡洛概率模拟 | `ria/calc/montecarlo.py::run_monte_carlo`、`sample_quantile`；`config/profile_rules.yaml::monte_carlo` |
| P1-3 实地踩点回填与微观校准 | `ria/revenue/field_audit.py`（`evaluate_field_audit`、`evaluate_property_checks`、`evaluate_micro_exposure`、`resolve_funnel_rates`）、`config/field_audit_rules.yaml`、`ria/revenue/model.py::_resolve_calibration`（`field_audit` 分支） |
| P2-1 多候选点位排序 / 帕累托前沿 | `ria/report/ranking.py::score_candidate`、`rank_candidates`；`config/profile_rules.yaml::site_ranking` |
| P2-2 租约与加盟合同生命周期 | `ria/calc/lifecycle.py::normalize_lease_contract / normalize_franchise_contract / simulate_lifecycle_cashflow`；`config/contract_rules.yaml` |
| P2-3 投后实绩归因 / 经验贝叶斯 / 参考店回流 | `ria/revenue/calibration_feedback.py::attribute_profit_variance / compute_empirical_calibration / actual_to_reference_store`；`ria/plans/service.py::record_actual / list_actuals / delete_actual`（`store_actuals` 表） |
| 品类基准与模型默认系数 | `ria/revenue/benchmarks.py::CATEGORY_BENCHMARKS`、`DEFAULT_MODEL_CONFIG`（含 P0 新增键）、`NON_NUMERIC_OVERRIDE_KEYS` |
| 场景模板（商场店/社区店） | `config/scenarios.yaml` → `ria/scenarios/templates.py::list_templates / get_template / build_plan_draft` |
| 画像规则 | `config/profile_rules.yaml` → `ria/report/rules.py::apply_profile_rules` |
| 风险规则（26 类）+ 三层门禁分类 | `config/profile_rules.yaml` → `ria/report/risks.py::evaluate_risks`、`classify_risk_tiers`、`RISK_CODES`、`defaults_used_flag` |
| 建议/免责/措辞软化 | `ria/report/advice.py::DISCLAIMER`、`worst_case_cash_need`、`conditional_statements`、`soften_absolute_wording` |
| 报告构建（标题回退 / 参数来源声明 / 对比表软化） | `ria/report/builder.py::build_report / to_markdown / render_markdown`、`_resolve_report_subject`、`_collect_assumptions`、`_build_comparison_section` |
| 方案库/对比 | `ria/plans/service.py::PlanService`、`ria/plans/compare.py::build_comparison` |

**主要入口（冻结签名）**

```python
from ria.calc import compute            # compute(params, profile=None, *, revenue_inputs=None, level="base") -> CalcResult
from ria.calc import validate_params    # validate_params(params, *, allow_zero_order_value=False) -> CostParams
from ria.revenue import estimate, estimate_batch  # estimate(snapshot, profile, params=None, reference_store=None) / estimate_batch(snapshots, profile, ...)
from ria.scenarios import build_plan_draft
from ria.report import apply_profile_rules, evaluate_risks, build_report
from ria.report.risks import defaults_used_flag, classify_risk_tiers, RISK_CODES
from ria.report.reverse_stress import evaluate_reverse_stress, evaluate_franchise_claim
```

---

## 2. 财务公式与口径（T1：`ria/calc/engine.py::compute`）

### 2.1 初始投入（一次性投入）

```
租金押金     rent_deposit    = monthly_rent × deposit_months
装修工程     decoration_cost = store_area × decoration_cost_per_sqm
初始投入合计 total_initial_investment
  = franchise_fee + rent_deposit + decoration_cost + equipment_cost
  + initial_material_cost + other_initial_cost            # 旧 API 6 项（始终输出明细）
  + transfer_fee + franchise_deposit + design_fee + training_fee
  + license_fee + opening_marketing_cost + software_system_cost + working_capital
                                                          # 扩展 8 项（金额 ≠ 0 才输出明细）
```

- 出处：`ria/calc/engine.py::_initial_amounts`（合计）、`_build_initial_items`（明细行）。
- 每个 `CostItem` 带中文 `label`（`COST_PARAM_LABELS`）、`category="initial"`、`group="一次性投入"`、
  公式 `note`（如 `40㎡ × 1,500.00 元/㎡`）与 `source`（`ria/calc/engine.py::_item_source`）：
  - `params.extras["defaults_used"]` 为假（默认/用户逐项填写）：派生项（租金押金、装修工程）为 `SourceRef.assumption(口径公式)`，
    其余为 `SourceRef.user("用户输入：<label>")`；`CalcResult.sources[0]` 为 `SourceRef.user("用户输入：一次性投入与月度经营参数")`；
  - `params.extras["defaults_used"]` 为真（成本参数是表单初始示例默认值，未逐项核对）：所有明细行与 `sources[0]` 统一标为
    `SourceRef.assumption("参数表单值（初始为示例默认值，需按实际核实）")`（note 说明「请按品牌方合同与当地行情核实」）。
  月度明细（§2.2）遵循同一规则（`_build_monthly_items` 同样调用 `_item_source`）。
- 旧 API 基线：`80,000 + 30,000(押金 3×10,000) + 60,000(40㎡×1,500) + 100,000 + 15,000 + 20,000 = 305,000`
  （`ria/calc/defaults.py::make_legacy_params`，回归见 `tests/unit/test_calc_legacy.py`）。
- 参考区间（示例）：`config/cost_defaults.yaml::items.*.range`（如加盟费 0/50,000/200,000；装修 800/1,500/3,000 元/㎡）。

### 2.2 月度 P&L（稳态月口径，不含爬坡影响）

```
月营收 monthly_revenue = daily_customers × average_order_value × operating_days_per_month

固定月度成本 fixed_monthly_costs
  = monthly_rent + employees × average_salary + monthly_utilities + monthly_other_cost
  + monthly_marketing + monthly_maintenance + monthly_packaging + monthly_insurance
  + monthly_manager_cost + 月折旧摊销

比例型变动成本率 variable_rate
  = material_cost_ratio + tax_rate + platform_commission_rate + franchise_royalty_rate

月总成本 monthly_total_cost = fixed_monthly_costs + monthly_revenue × variable_rate
月净利   monthly_net_profit = monthly_revenue − monthly_total_cost
净利率   profit_margin       = monthly_net_profit ÷ monthly_revenue（营收为 0 时取 0）
```

- 出处：`ria/calc/engine.py::_fixed_costs`（固定成本项集合与折旧），`_evaluate`（P&L 汇总），`_build_monthly_items`（明细行）。
- 成本归类：包装耗材、维修、保险、店长/托管费、营销按**固定元/月**计入；食材、税费及附加、平台佣金、品牌权益金按**占营收比例**计入变动成本。
- 旧 API 基线：月营收 81,000；固定成本 35,500（租金 10,000 + 人工 4×5,000 + 水电 2,500 + 其他 3,000）；
  变动成本 = 81,000 × 35% = 28,350；月总成本 63,850；月净利 17,150；净利率 21.17%。
- 默认营业天数 `operating_days_per_month = 30`；可设 (0, 31]，< 20 天给业务提示（`validate_params` / `param_warnings`）。
- 参数校验（`ria/calc/validation.py::_validate_cost_params`）：面积 > 0、客单价 > 0、员工数非负整数、
  日客流 ≥ 0、食材率 ∈ (0,1]、三个比率 ∈ [0,1)、合计变动成本率 ≤ 1、金额项 ≥ 0、押金/爬坡/折旧月数非负整数、
  营业天数 ∈ (0,31]、爬坡系数 ∈ (0,1]、情景系数 > 0、预算 ≥ 0、区间 `low ≤ base ≤ high`。
  不合法一律抛中文 `RiaValidationError`；非阻断问题写入 `CalcResult.warnings`。

### 2.3 折旧摊销

```
未开启：depreciation_months = 0（默认）→ 折旧 = 0，固定成本与旧 API 完全一致
开启：  asset_base = Σ amounts[key]（key ∈ depreciable_asset_keys）
        月折旧摊销 = asset_base ÷ depreciation_months    # 计入固定成本
```

- 出处：`ria/calc/engine.py::_resolve_asset_keys`、`compute`。
- 未指定 `depreciable_asset_keys` 时取 `config/cost_defaults.yaml::default_depreciable_asset_keys`
  = `[decoration_cost, equipment_cost, software_system_cost]`（装修工程 + 设备购置 + 软件系统）。
- 押金、首批物料、流动资金不参与折旧；不存在的 key 忽略并写入 `warnings`；资产合计为 0 时提示按 0 计。
- 折旧只影响月度成本/净利/保本/回本，不影响一次性投入合计；敏感性「初始投入」因子与三情景**不联动折旧**。

### 2.4 爬坡期

- 启用条件：`ramp_months > 0`（默认 0 = 关闭；此时即使给了 `ramp_curve` 也忽略并提示）。
- 系数来源（`ria/calc/engine.py::_resolve_ramp`）：
  1. `ramp_curve` 非空 → 直接作为逐月系数（长度不一致时提示并以 `ramp_curve` 为准）；
  2. `ramp_curve` 为空 → 从 `ramp_start_ratio` 线性爬坡到 1.0：
     `ratio_k = start + (1 − start) × (k−1)/(n−1)`（`n = 1` 时 `[start]`）。
- 爬坡期第 k 月现金流：`monthly_revenue × ratio_k × (1 − variable_rate) − fixed_monthly_costs`
  （固定成本照付，变动成本随营收同比例变化），爬坡期结束后系数 = 1.0。
- 生效序列保存在 `CalcResult.ramp`。

### 2.5 盈亏平衡（完整口径）

```
单位贡献率 = 1 − variable_rate
保本日客流 break_even_daily_customers
  = fixed_monthly_costs ÷ [operating_days_per_month × average_order_value × (1 − variable_rate)]
保本日客流取整 break_even_daily_customers_rounded = ceil(保本日客流)
月保本营收 break_even_monthly_revenue = fixed_monthly_costs ÷ (1 − variable_rate)
```

- 出处：`ria/calc/engine.py::_break_even`。
- 固定成本含折旧摊销、人工、租金、水电、其他月度、营销、维修、包装、保险、店长/托管费；
  变动成本率为食材 + 税费及附加 + 平台佣金 + 品牌权益金。
- `1 − variable_rate ≤ 0` → 三个保本字段均为 `None` + 中文 `warnings`（旧 API 额外返回 `message`）。
- 旧 API 基线：固定成本 35,500、变动成本率 0.35 → 保本日客流 101.1396 → 取整 102；月保本营收 54,615.38。

### 2.6 静态回本 vs 累计现金流回本 vs ROI

| 指标 | 字段 | 公式 | 口径 |
|---|---|---|---|
| 静态回本 | `payback_months` | `total_initial_investment ÷ monthly_net_profit`（稳态月净利） | **旧 API 口径**；不看爬坡期、不计时间价值；月净利 ≤ 0 → `None` |
| 累计回本 | `cumulative_payback_month` | 逐月累计净现金流（起始 = −初始投入）首次 ≥ 0 的月份；当月内按 `(m−1) + (−上月累计) ÷ 当月现金流` 线性插值 | 计入爬坡期；**未启用爬坡时恒等于静态回本** |
| 月 ROI | `monthly_roi` | `monthly_net_profit ÷ total_initial_investment` | 初始投入为 0 → `None` |
| 年化 ROI | `annual_roi` | `monthly_roi × 12` | 未扣时间价值；年化≠承诺年收益 |

- 出处：`ria/calc/engine.py::_static_payback`、`_cumulative_payback`、`_payback_note`、`compute`。
- 累计回本模拟上限 `PAYBACK_HORIZON_MONTHS = 600` 个月；超出仍未转正 → `None`，`payback_note` 说明原因。
- 稳态月净利 ≤ 0 / 0 客流 → 两个回本字段均为 `None`，`payback_note` 与 `warnings` 给出中文原因（不使用误导性 "N/A"）。
- 旧 API 基线：静态回本 17.7843 个月；月 ROI 5.62%、年化 67.48%。

### 2.7 三情景（乐观 / 中性 / 悲观）

| 键 | 中文标签 | 日客流系数（默认） | 食材率变动（默认） |
|---|---|---|---|
| `optimistic` | 乐观 | `optimistic_traffic_multiplier = 1.2` | `optimistic_material_delta = −0.02` |
| `neutral` | 中性 | 1.0 | 0 |
| `pessimistic` | 悲观 | `pessimistic_traffic_multiplier = 0.8` | `pessimistic_material_delta = +0.02` |

- 出处：`ria/calc/engine.py::_scenarios`、`SCENARIO_LABELS`；系数来自 `CostParams` 字段（默认即旧 API 基线）。
- 情景只改「客流系数」与「食材率」（截断到 [0,1]），其余成本、折旧、爬坡与基准一致；
  `ScenarioResult.assumptions = {"traffic_multiplier": .., "material_delta": ..}`；
  每个情景独立计算月净利 / 静态回本 / 累计回本 / 保本日客流（用该情景的食材率）。
- 画像规则（T6）可调整悲观系数：保守 → 客流 ×0.75、食材率 +0.03（见第 5 节）。
- 旧 API 基线：乐观 29,624 / 10.2957 月；中性 17,150 / 17.7843 月；悲观 5,324 / 57.2878 月。

### 2.8 多因素敏感性与龙卷风（清单 7）

档位**围绕基准自适应**（不写死客流档位）；`value` 为该档位的**绝对参数值**；基准档 `is_base=True`。

| 因子 `factor` | 中文 | 敏感性档位（5 档） | 龙卷风低/高档 | 龙卷风目标指标 |
|---|---|---|---|---|
| `daily_customers` | 日客流 | 基准 ×0.6 / 0.8 / 1.0 / 1.2 / 1.4 | ×0.8 / ×1.2 | `monthly_net_profit` |
| `average_order_value` | 客单价 | 基准 ×0.8 / 0.9 / 1.0 / 1.1 / 1.2 | ×0.9 / ×1.1 | `monthly_net_profit` |
| `monthly_rent` | 月租金 | 基准 ×0.6 / 0.8 / 1.0 / 1.2 / 1.4 | ×0.8 / ×1.2 | `monthly_net_profit` |
| `material_cost_ratio` | 食材成本率 | 基准 −6 / −3 / 0 / +3 / +6 个百分点（截断到 [0,1]） | ±3 个百分点 | `monthly_net_profit` |
| `initial_investment` | 初始投入 | 基准 ×0.6 / 0.8 / 1.0 / 1.2 / 1.4 | ×0.8 / ×1.2 | `payback_months` |

- 出处：`ria/calc/engine.py::_FACTOR_SPECS`、`_sensitivity_and_tornado`。
- 基准 150 人/日 → 90 / 120 / 150 / 180 / 210；基准 500 人/日 → 300 / 400 / 500 / 600 / 700。
- `initial_investment` 因子只缩放一次性投入合计（稳态净利不变、只影响回本与 ROI）。
- 客流 / 客单价因子按倍率联动月营收；租金、食材率、初始投入只改对应成本项。
- `sensitivity`：5 因子 × 5 档 = 25 个 `SensitivityPoint`（含 `factor / factor_label / value / monthly_revenue /
  monthly_net_profit / payback_months / break_even_daily_customers / is_base / note`）。
- `tornado`：5 个 `TornadoItem`，**按 `swing = |high_target − low_target|` 降序**（稳定排序）；
  目标指标为 `None`（净利为负导致不可回本）时 `swing = 0.0` 排末尾，并在 `note` 说明；
  每项同时给出 `low_profit / high_profit` 与 `low/high_break_even_daily_customers`。
- 基线参数下龙卷风 swing：日客流 21,060 → 客单价 10,530 → 食材率 4,860 → 月租金 4,000 → 初始投入约 7.11 个月。

### 2.9 预算评估

- 预算取 `params.budget`；为空时回落 `profile.budget`（`ria/calc/engine.py::compute`）。
- `difference = budget − total_initial_investment`：`≥ 0` → `budget_status="within"`、`budget_remaining=difference`、`budget_exceeded=0`；
  `< 0` → `status="over"`、`remaining=0`、`exceeded=|difference|`；`budget=None` 时三者均为 `None`。
- 旧 API 基线：预算 300,000 → `over`，超支 5,000。

---

## 3. 区间口径（`revenue_inputs` 低/中/高三档）

- `RevenueEstimate.to_financial_inputs()` 返回 `{"daily_customers": {low,base,high}, "average_order_value": {...}, "monthly_revenue": {...}}`
  （`ria/contracts.py::RevenueEstimate.to_financial_inputs`）。
- `compute(params, profile, revenue_inputs=..., level="base")`（`ria/calc/engine.py::compute`）：
  1. 用 `level ∈ {low, base, high}` 决定标量基准（`daily_customers` / `average_order_value` / `monthly_revenue`）并覆盖 params 中的同名值；
  2. 三档分别计算月营收、月净利、静态回本，填充 `monthly_revenue_range`、`monthly_net_profit_range`、`payback_months_range`。
- `payback_months_range` 方向：**low = 高营收档回本（最快）、base = 中档、high = 低营收档回本（最慢）**，
  以保证 `low ≤ base ≤ high`；任一档不可回本 → `payback_months_range = None` + 中文 `warnings`（不产生非法区间）。
- `monthly_revenue_range` 优先取 `monthly_revenue` 档，缺失时用 `daily_customers × average_order_value × 营业天数`；
  若出现非单调（如变动成本率过高）则跳过该区间并提示。
- `params_snapshot` 记录实际生效的客流与客单价（便于复算）。
- **默认 0 口径与 D3 修复**：T3 模板 `build_plan_draft().params` 与界面/CLI 默认的 `daily_customers = average_order_value = 0`
  （不把示例数字冒充用户锚点），由位置营收区间提供。`compute` 在应用区间前会先用 `revenue_inputs_order_value_is_valid`
  探针判断 `revenue_inputs` 是否给出了有效客单价（`average_order_value` 三档均 > 0 且合法）：有效时允许
  `params.average_order_value == 0`（负值仍拒绝；随后用区间档位覆盖），无效/未提供区间且客单价为 0 时仍抛中文
  「客单价必须大于 0…」。`validate_params(params, *, allow_zero_order_value=False)` 提供同一可选开关供界面提交前校验使用
  （界面按「已接入有效营收区间」决定是否放行；无快照且未手工填写时给中文错误并提示先查询点位快照或填写日客流/客单价）。
  无需再把营收中值回填进 `params`（避免估算值被 T3 再次当作「用户输入锚点」）。

---

## 4. 位置指数 → 经营假设（T3：`ria/revenue/model.py::estimate`）

### 4.1 输入与「指数不是人数」

- 输入：`SiteSnapshot`（T2 生产）、`UserProfile`（T4 生产）、可选 `CostParams`（营业天数/客单价锚点/覆盖配置）、
  可选 `ReferenceStore`（参考店）。只通过 `ria/contracts.py` 的容错访问器读取快照，不猜结构。
- **口径底线**：
  - `daily_traffic`（工作日/周末/节假日）与 `hourly_traffic`（小时）均为**相对指数**，**不是人数**；
    真实 MCP 量级约 10^4~10^6（随统计范围/半径/城市/月份变化）；
  - 月均 / 月级数据**不是实时数据**；所有输出均为低/中/高**区间**，不是单点保证值；
  - 未校准（默认）时相对热度因子 = 1.0 并给出中文警告；任何「指数→人数」的换算必须通过同口径参考店或显式锚点；
  - mock 数据（`snapshot.is_mock=True`）在 `warnings`、`sources`、报告与 UI 里都标注「示例数据（mock）」。

### 4.2 综合日指数与高峰期

```
综合日指数 site_index = Σ_d w_d × 日型指数_d          # d ∈ daily_traffic 实际提供的日型，w 归一化
默认权重：workday 0.70 / weekend 0.25 / holiday 0.05   # DEFAULT_MODEL_CONFIG["day_type_weights"]
日均指数 simple_index = 日均值（各日型均值或 uv_index） # snapshot_traffic_index 口径 = 参考店校准用
```

- 出处：`ria/revenue/model.py::_compute_site_index`、`ria/revenue/benchmarks.py::DEFAULT_MODEL_CONFIG`。
- 无 `daily_traffic` 时回落到 `snapshot_traffic_index`（`uv_index`）并给 warning「口径可能不同」。
- 高峰时段：`hourly_traffic` 中小时指数 ≥ 峰值 × 80% 的小时（`_compute_peak_hours`，阈值可覆盖）；
  结果写入 `extra["hourly_peak_hours"] / extra["peak_hour_share"]` 与假设文字，**不直接换算人数**。

### 4.3 校准优先级与公式（日客流，P0-1 五级 → P1-3 六级阶梯）

| 优先级 | `calibration` | 条件 | 日客流公式 |
|---|---|---|---|
| 1 | `reference_store` | 参考店 `daily_customers > 0` 且 `traffic_index > 0`，候选点日均指数 > 0 | 未修正日客流 = 参考店日客流 × (候选点日均指数 ÷ 参考店指数)；再乘竞争修正、可达修正；区间含参考店 ±15% |
| 2 | `field_audit`（**P1-3 新增**，`snapshot.extra["field_audit"]` / `params.extras["field_audit"]`，params 优先） | 回填了有效实测客流计数（过路客流漏斗法或竞品小票对标法） | `Q_field = 日均有效过路客流 ×（昭示捕捉率 × micro_exposure_factor）× 进店转化率` 或 `竞品日单量 × 相对折算系数 × micro_exposure_factor`；**直接采用实地实测口径，不再乘竞争/可达修正**；来源 `SourceRef.user("实地踩点实测数据…")`；不再触发 `LOCATION_UNCALIBRATED` |
| 3 | `category_benchmark` | 存在**显式锚点**且综合日指数 > 0（或显式 opt-in 品类配置锚点） | 品类基准日客流区间 × 相对热度（弹性 0.80，夹紧 0.2~5.0，±15%）× 竞争修正 × 可达修正 |
| 4 | `peer_relative`（**P0-1 新增**，`estimate_batch` 或 `params.extras["revenue_model"]["peer_index_densities"]` ≥2 个同月同口径对照点） | 多候选点同口径相对校准：`相对热度 = clamp(clamp(密度 ÷ 对照集合密度几何均值, 0.25, 4.0)^0.45, 0.55, 1.85)`，区间 ±18%；`capture_rate=None`；必给半校准 warning（适用于点位横向对比排序，单点绝对客流仍需参考店或实地计数核实） |
| 5 | `district_relative`（**P0-1 新增**） | `snapshot.extra["district_baseline"]` 含同口径 `index_density` 或 `index`（+ 面积/月/来源）；月份一致；保守弹性 0.45、夹紧 0.55~1.85、±18%；`capture_rate=None`；半校准 warning；mock 示例基准仅在 `RIA_LOCATION_DISTRICT_BASELINE=1` 时附带（默认关闭，不额外耗积分） |
| 6 | `uncalibrated`（**单点默认**） | 无参考店、无显式锚点、无对照点、无行政区基准、无实地踩点计数（或数据无效） | 品类基准日客流区间 × **1.0** × 竞争修正 × 可达修正；`capture_rate=None`；必须给未校准 warning（D1 防呆底线：单点默认仍为 uncalibrated、relative_heat=1.0） |

- 出处：`ria/revenue/model.py::_resolve_calibration`、`_peer_calibration`、`_district_calibration`、`estimate_batch`、`_resolve_anchor`；
  `field_audit` 分支见 `ria/revenue/field_audit.py::evaluate_field_audit`。
- **P1 优先级完整顺序**：`reference_store > field_audit > category_benchmark > peer_relative > district_relative > uncalibrated`
  （`estimate_batch` 中 `field_audit` 同样优先于 `peer_relative`）。
- **围栏面积密度归一化（P0-1）**：`site_index_density = 综合日指数 ÷ scope_area_km2`；
  面积优先取 `snapshot.extra/site.extra["scope_area_km2"]` → `CIRCLE(...)` WKT（半径米）→ `POLYGON(...)` WKT（经纬度等距投影 + 鞋带公式）→ `radius_m`；
  纯 AOI 无面积元数据时退回原始指数（`density_basis="raw_index"`）并在 peer/district 分支给出「统计范围面积缺失，按原始指数比较，口径可能存在尺度差异」警告。
  示例（mock 夹具）：春熙路 1km 围栏 ≈ 337,559 指数/km² vs 建设路 0.5km 围栏 ≈ 122,470 指数/km²（密度比约 2.76×，消除了 4× 几何面积偏差）。
- **批量入口**：`ria.revenue.estimate_batch(snapshots, profile, params=None, reference_store=None) -> list[RevenueEstimate]`：
  对每个快照取同批次中同月份、同 `density_basis`、密度有效的全部候选点（含自身，≥2 个）作为对照集合，经 `peer_index_densities` 传入 `estimate()`；
  不修改调用方 `params`；参考店 / 显式锚点优先级仍高于 `peer_relative`。
- **参考店校准**（`calibration="reference_store"`）：
  - 参考店指数视为「日均指数」（与 `snapshot_traffic_index` 同口径：`daily_traffic` 各日型均值 / `uv_index`），不做营业日历加权；
  - `low = 未修正 × (1−15%) × comp.low × reach.low`，`base = 未修正 × comp.base × reach.base`，`high = 未修正 × (1+15%) × comp.high × reach.high`；
  - `relative_heat` = 候选点日均指数 ÷ 参考店指数（±15%）；`capture_rate` = 隐含每单位指数进店客流（人/指数单位）；
  - 参考店数据不完整 → warning「参考店校准失败…」并按下一优先级回退。
  - 示例（与 mock 夹具同尺度）：参考店日客流 150 人、参考店指数 = 站点日均指数（1.0 倍）→ 未修正日客流 150，
    社区示例点乘竞争 0.809 × 可达 0.850 → 中值约 103 人/日（见 `docs/DEMO.md`）。
- **相对热度 / 显式锚点**（`calibration="category_benchmark"`）：
  - `raw_ratio = 综合日指数 ÷ 锚点`，`ratio = clamp(raw_ratio, 0.2, 5.0)`，`相对热度 = ratio^0.80`，区间 ±15%；
  - 锚点来源与优先级：`params.extras["revenue_model"]`（或 `params.extras` 顶层）> `profile.extra` > `snapshot.extra`，
    键名 `anchor_traffic_index / anchor_index / benchmark_traffic_index / city_average_traffic_index`（`anchor_origin="override"`）；
    自定义 `category_benchmark` 自带锚点同样视为显式锚点；
  - **品类内置配置锚点默认不生效**（`use_category_anchor=True` 才 opt-in，`anchor_origin="config_opt_in"`，并附警告）——
    因为内置锚点（500~800）来自小尺度样例，而真实 MCP 指数为 10^4~10^6，隐式套用会使相对热度被 clamp 到 5.0、营收虚高数倍（G1 D1 修复，`tests/unit/test_revenue_t2_fixtures.py`）。
  - **尺度要求**：显式锚点必须与候选点综合指数同口径、同统计范围、同尺度；跨范围/跨月份的指数不可直接比较。
- **未校准**（默认路径）：`relative_heat = 1.0`（低/中/高均 1.0），`calibration_note` 写明原因与公式，
  `warnings` 含「未校准：缺少同口径基准（参考店 / 同城均值 / 显式锚点）；相对热度按 1.0 处理…」。
  `estimate` 不会因上游 `params.daily_customers / average_order_value == 0` 而启用隐式锚点：客单价只用参考店 / 用户输入（>0）/ 品类基准，
  日客流按上表三档优先级决定。

### 4.4 竞争修正（P0-3 供需分母 + 竞争增强不抬高营收 + 同品牌蚕食）

```
raw_load       = 实际密度 ÷ 参考密度(6.0 个/km²)          # 缺失密度时用 数量 ÷ 参考数量(20 个)
demand_support = clamp(relative_heat_base ** 0.60, 0.60, 2.50)   # P0-3：客流分母（相对热度越高惩罚越轻）
effective_load = raw_load ÷ demand_support
base           = clamp(1 / (1 + 0.12 × max(0, effective_load − 1)), 0.70, 1.0)
low = max(0.70, base × 0.92) ；high = min(1.0, base × 1.08)
```

- 出处：`ria/revenue/model.py::_compute_competition`；默认系数在 `DEFAULT_MODEL_CONFIG`
  （`competition_reference_density_per_km2=6.0`、`competition_reference_count=20.0`、`competition_elasticity=0.12`、
  `competition_floor=0.70`、`competition_band=0.08`、`competition_demand_gamma=0.60`、`competition_demand_min=0.60`、`competition_demand_max=2.50`）。
- **两条数学性质**：① `relative_heat_base == 1.0`（单点未校准或固定客流）时 `demand_support = 1.0`、`effective_load = raw_load`，与原公式逐位一致；
  ② 固定客流时竞争增强 → 系数严格单调不增且 ≤ 1.0；跨商圈比较时，高客流核心商圈因 `demand_support > 1.0`，竞争惩罚显著轻于同密度的低客流商圈。
- **四档集聚状态**（写入 `RevenueEstimate.extra["competition_analysis"]["agglomeration_stage"]`）：
  `sparse_unproven`（密度 < 2.0/km²，供给稀少需求待验证）→ `healthy_cluster`（密度 ≥2.0 且 effective_load ≤1.5，良性集聚）
  → `crowded`（1.5 < effective_load ≤ 3.0，竞争拥挤）→ `oversaturated`（effective_load > 3.0，过密内卷）。
- **同品牌蚕食**（`_compute_self_cannibalization` → `extra["self_cannibalization"]`）：扫描 `competition.items`，按 `profile.brand`/`params.brand_name`
  （规范化子串/名称匹配，忽略空白标点；占位词「待定/未定/…」不扫描）统计 500m / 1000m 内同品牌门店数；缺失 `distance_m` 且统计半径 ≤1000m 时计入 1000m 桶；
  500m 内 ≥1 家 → `SELF_CANNIBALIZATION(high)`；500m 内 0 家但 1000m 内 ≥2 家 → `medium`。
- 低于参考密度**不给奖励**（=1.0），高于参考密度才温和下调；下限 0.70。
- 缺失竞争数据 → 修正 = 1.0 + warning；说明文字固定注明「点位数量可能包含同一商场分区，不代表独立门店数」。

### 4.5 可达修正（步行覆盖）

```
raw  = clamp((步行 15 分钟可达面积 ÷ 1.5) ** 0.20, 0.85, 1.10)
base = 1 + w_store × (raw − 1)        # w_store: mall 0.5 / community 1.0 / street 0.8
low/high = base × (1 ∓ 5%)
```

- 出处：`ria/revenue/model.py::_compute_reach`；面积取 `snapshot_walk_area_km2(snapshot, 15)`（缺失时按可用档位）。
- 缺失/非正面积 → 修正 = 1.0 + warning；面积越大修正越高；社区店权重更高、商场店较低。

### 4.6 客单价（锚点 + 消费画像有限调整）

```
锚点优先级：参考店 average_order_value（>0，±10%）> 用户输入 params.average_order_value（>0，±10%）> 品类基准区间
消费画像（优先 dining_consumption_level，其次 consumption_level）：
  分支 1（high/low 标签，兼容既有）：tilt = (p_high − p_low) ÷ Σp
  分支 2（价格区间桶，P0-2 新增）：解析 0-49 / 50-99 / 100-199 / 500- / ≤30 / ≥200
    桶中值：区间 (a+b)/2；开放上限 [a,∞) 取 1.25a；开放下限 [0,b] 取 0.5b
    期望餐饮消费 E = Σ p_i·m_i；低消费占比 = Σ(mid ≤ 50)；高消费占比 = Σ(mid ≥ 100)
    等效 tilt = 高消费占比 − 低消费占比
factor = clamp(1 + 0.30 × tilt, 0.82, 1.18)         # 最大 ±18%
客单价区间 = 锚点区间 × factor
价格带错配诊断（fit.evaluate_price_tier_fit → extra["price_tier_fit"]）：
  锚点客单价 > E × 1.60 或 > 商圈 80% 消费累积上限 → mismatch=True → 风险 PRICE_TIER_MISMATCH
```

> 上游默认把 `params.average_order_value` 置 0（界面/CLI 不把示例基线当用户锚点）→ 走「品类基准区间 × 消费画像」；
> 提供同口径参考店且给出客单价时，参考店客单价优先作锚点（未给客单价则仍取品类基准）。

- 出处：`ria/revenue/model.py::_compute_aov`、`_compute_consumption_profile`；`ria/revenue/fit.py::compute_price_bucket_profile / evaluate_price_tier_fit`；
  系数在 `DEFAULT_MODEL_CONFIG`（`aov_consumption_strength=0.30`、`aov_max_adjustment=0.18`、`aov_user_band=0.10`、`aov_reference_band=0.10`、
  `price_tier_low_max=50`、`price_tier_high_min=100`、`price_tier_mismatch_ratio=1.60`、`price_tier_p80_share=0.80`、`price_tier_open_upper_factor=1.25`、`price_tier_open_lower_factor=0.50`）。
- 无消费画像 → `factor = 1` + warning；T2 真实返回的 `dining_consumption_level` 为价格区间桶 → 走分支 2
  （`extra["consumption_profile_key"] == "dining_consumption_level"`，不再回落到 consumption_level）；high/low 标签用例行为不变。
- 定位：客单价只做**有限**倾斜（上限 ±18%），不是精确预测。

### 4.7 月营收与营业天数

```
月营收 = 日客流 × 客单价 × operating_days_per_month
营业天数：取 params.operating_days_per_month（> 0），否则默认 30（非正值给 warning）
低/中/高：分别按日客流、客单价的 low/base/high 相乘；四舍五入到 2 位小数（系数 4 位）
```

- 出处：`ria/revenue/model.py::estimate`、`_make_range`（强制 `low ≤ base ≤ high`）。
- 输出字段：`daily_customers / average_order_value / monthly_revenue`（均 `RangeValue` 带 `unit` 与 `source`）、
  `capture_rate / competition_adjustment / reach_adjustment / relative_heat`、`calibration / calibration_note`、
  `assumptions`（每条带 `SourceRef`）、`sources`、`warnings`、`site_id / site_name / month / is_mock`、`extra`。

### 4.8 品类基准（示例配置，非官方统计）

出处：`ria/revenue/benchmarks.py::CATEGORY_BENCHMARKS`（`kind=benchmark`，带说明；可按品牌/城市/参考店覆盖）。

| 品类（别名） | 日客流 low/base/high（人/日） | 客单价 low/base/high（元/人） | 示例配置锚点（默认不生效，仅 opt-in） |
|---|---|---|---|
| 奶茶/茶饮（奶茶、茶饮、饮品、新茶饮） | 100 / 145 / 200 | 12 / 16 / 22 | 800 |
| 咖啡 | 60 / 105 / 165 | 18 / 26 / 36 | 700 |
| 快餐/简餐 | 110 / 170 / 250 | 16 / 23 / 32 | 800 |
| 火锅 | 30 / 55 / 90 | 55 / 80 / 115 | 600 |
| 早餐 | 80 / 140 / 210 | 7 / 11 / 16 | 500 |
| 烘焙/面包 | 50 / 95 / 150 | 16 / 25 / 38 | 650 |
| 通用（未识别/未提供品类） | 70 / 120 / 190 | 15 / 22 / 32 | 无 |

### 4.9 模型配置覆盖入口

- 覆盖位置优先级：`params.extras["revenue_model"]`（或 `params.extras` 顶层）> `profile.extra` > `snapshot.extra`（`ria/revenue/model.py::_extract_overrides`）。
- 可覆盖键（`OVERRIDABLE_CONFIG_KEYS`）：`day_type_weights`、`heat_elasticity`、`heat_uncertainty`、`heat_ratio_min/max`、
  `competition_reference_density_per_km2`、`competition_reference_count`、`competition_elasticity`、`competition_floor`、
  `competition_band`、`walk_area_reference_km2`、`reach_elasticity`、`reach_min/max`、`reach_band`、`reach_store_type_weights`、
  `aov_consumption_strength`、`aov_max_adjustment`、`aov_user_band`、`aov_reference_band`、`reference_uncertainty_band`、
  `peak_hour_threshold_ratio`、`operating_days_default`。
- 显式锚点别名：`anchor_traffic_index / anchor_index / benchmark_traffic_index / city_average_traffic_index`；
  opt-in：`use_category_anchor=True`；自定义品类基准：`category_benchmark={label, daily_customers:{low,base,high}, average_order_value:{...}, anchor_traffic_index?}`。

---

### 4.10 P0-2 客群匹配度 / 时段对齐 / 价格带诊断（`ria/revenue/fit.py` + `config/category_profiles.yaml`）

- **客群-品类匹配度**（`evaluate_audience_fit(snapshot, category_key, profile_cfg)` → `extra["audience_fit"]`）：
  - 子项得分 ∈ [0,1]：年龄 = clamp(目标年龄段占比 ÷ `target_age_benchmark_share`, 0, 1)；
    偏好 = clamp(命中 `preference_keys` 占比 ÷ `preference_benchmark_share`, 0, 1)；
    TGI = clamp((目标年龄段平均 TGI − 0.50) ÷ (1.50 − 0.50), 0, 1)。
  - 加权得分 `score = Σ w_i·得分_i`（默认权重 年龄 0.45 / 偏好 0.35 / TGI 0.20）；缺失子维度按可用维度重归一化权重；全部缺失 → `status="insufficient_data"`、`score=None`、`factor=1.0`。
  - 温和系数 `factor = 0.90 + (1.10 − 0.90) × score ∈ [0.90, 1.10]`。
  - **默认仅诊断提示**（`DEFAULT_MODEL_CONFIG["enable_audience_adjustment"]=0.0`，不乘入日客流）；
    显式 `params.extras["revenue_model"]["enable_audience_adjustment"]=True` 时才把 `factor` 乘入日客流（`extra["audience_fit"]["applied"]=True`）。
  - `score < 0.45` → `AUDIENCE_MISMATCH(medium)`；`< 0.30` → `high`（阈值 `config/profile_rules.yaml::risks.audience`）。
- **时段-业态对齐**（`evaluate_time_slot_fit(snapshot, category_key, profile_cfg)` → `extra["time_slot_fit"]`）：
  - `coverage = |采样小时 ∩ primary_hours| ÷ |primary_hours|`；
  - **防误判守卫**：采样小时 < 4 或 `coverage < 0.30` → `status="insufficient_hours"`、`mismatch_level="none"` + 核实提示，**绝不误报** `TIME_SLOT_MISMATCH`；
  - 覆盖充分：`alignment_ratio = 主营时段指数均值 ÷ 全部采样小时指数均值`；`< 0.75` → `TIME_SLOT_MISMATCH(medium)`，`< 0.55` → `high`（`risks.time_slot`）。
  - T2 位置层 `DEFAULT_HOURS` 已扩充为 `(8, 9, 11, 12, 14, 15, 17, 18, 19, 20, 21)`（云睿小时接口支持逗号拼接多小时，单次调用不增加积分）。
- **餐饮价格带匹配**：见 §4.6（`extra["price_tier_fit"]`；`PRICE_TIER_MISMATCH` 触发条件为 `mismatch=True`）。
- 配置 `config/category_profiles.yaml` 覆盖 7 个品类（milk_tea / coffee / fast_food / hotpot / breakfast / bakery / generic），
  逐品类给出目标年龄段、基准占比、偏好键、主营时段、`crowd_bias`；为示例假设配置，可被上层覆盖（路径可用 `RIA_CATEGORY_PROFILES_PATH` 重定向）。

---

### 4.11 P1-1 双渠道（堂食 + 外卖）与门店产能上限（`ria/revenue/channels.py`）

- **渠道配置**（`config/category_profiles.yaml` 各品类 `channel_defaults`）：`default_delivery_share`（按店型
  mall/community/street/default，示例：奶茶商场 25% / 社区 40%、火锅 15%、快餐 35%）、`delivery_aov_multiplier`
  （外卖客单价系数，1.05~1.12）、`delivery_commission_rate_default`（外卖有效扣点 0.18~0.22）、
  `packaging_cost_per_order`（单均包材 1.0~5.0 元/单）、`bike_area_reference_km2`（参考 5.0 km²）。
  可由 `params.extras["channel_model"]` 覆盖（`enabled` / `delivery_share` / `delivery_aov_multiplier` /
  `delivery_commission_rate` / `packaging_cost_per_order` / `cap_at_capacity` / `bike_minutes`）。
- **骑行可达修正**（`compute_bike_reach_factor`）：读取 `snapshot.reach.bike`（10 分钟，`snapshot_reach_area_km2`；
  mock 示例夹具默认一并返回 `reach.bike`，真实 MCP 仅在 `RIA_LOCATION_REACH_MODES` 包含 `bike` 时查询，不强制增加调用）：
  `bike_factor = clamp((bike_area ÷ ref_km2)^0.20, 0.85, 1.15)`；缺失骑行数据 → 1.0 + 警告。
- **双渠道拆分**（开启 `channel_model.enabled=True` 时写入 `RevenueEstimate.extra["channels"]`）：
  ```
  dine_in_orders  = daily_customers × (1 − delivery_share)
  delivery_orders = daily_customers × delivery_share × bike_factor
  月营收 = dine_in_orders × AOV × days + delivery_orders × (AOV × delivery_aov_multiplier) × days
  ```
  未开启（默认 False）时 `estimate()` 数值与 P0/旧基线逐位一致（`extra["channels"]` 不输出）。
- **双渠道成本联动**（`ria/calc/engine.py::_channel_cost_context`，仅当 `params.extras["channel_model"]["enabled"]` 为真）：
  ```
  外卖营收占比 = share·bike·mult ÷ ((1−share) + share·bike·mult)
  平台佣金     = 外卖营收 × 外卖佣金率           # 仅对外卖营收计提，不乘堂食营收
  包材耗材     = 固定月包材 + 外卖月单量 × 单均包材
  有效佣金率   = 平台佣金 ÷ 月营收               # 进入引擎 effective variable_rate，保本/情景/逆向口径自洽
  ```
  外卖单量 = 月营收 ÷（客单价 × 分母）× share × bike；未开启时成本明细与旧基线 0 变化。
  界面/演示在 `estimate()` 后调用 `channels.channel_calc_payload` 把解析后的
  `delivery_aov_multiplier / bike_reach_factor / delivery_commission_rate / packaging_cost_per_order`
  同步回 `params.extras["channel_model"]`（`flows.sync_channel_model`），保证 calc 与 estimate 同口径。
- **门店日产能上限**（`capacity` 配置，`compute_capacity_limit`）：
  ```
  Q_max = min(store_area × max_orders_per_sqm_day, employees × max_orders_per_employee_day)
  ```
  （面积或员工为 0 时仅取有效项；示例奶茶 14 单/㎡·日、120 单/人·日；火锅 1.8、25）。
  - **默认仅诊断**：`estimate()` 始终在 `extra["capacity"]` 输出 `Q_max`、`utilization_ratio = base / Q_max`、
    `utilization_ratio_high`、`limiting_factor`、`exceeded ∈ none / high_only / base`；
    `base > Q_max` → 风险 `CAPACITY_EXCEEDED(high)`（仅 `high > Q_max` → `medium`）。
  - `channel_model.cap_at_capacity=True` 时把日客流低/中/高三档截断至 `Q_max`（`channels.cap_daily_range`），
    并在 `warnings` 与 `assumptions`（`field="capacity"`）注明「受门店面积/人力产能上限封顶」。

### 4.12 P1-3 实地踩点回填与微观校准（`ria/revenue/field_audit.py` + `config/field_audit_rules.yaml`）

- **输入**：`snapshot.extra["field_audit"]` 或 `params.extras["field_audit"]`（两者合并时 params 覆盖同名键）：
  - `property_checks`：物业硬件项（`fire_safety` 全品类必检、`exhaust_and_env` 重油烟品类 fast_food/hotpot 必检、
    `power_capacity` / `water_drainage` 全品类必检、`rider_access` 在外卖占比 ≥ 30% 时为关键风险提示）；
    取值支持布尔或 `pass / fail_blocking / fail_remediable / unknown`（含中文别名）。仅当 `blocking=true` 且
    `applicable` 的必检项为 `fail_blocking`（不可整改）时 `blocked=True` → 风险 `PROPERTY_COMPLIANCE_BLOCK(high)` →
    三层门禁强制 **🔴 红线拦截**（无条件 hard_kill，不因租金低或营收高绕过）。`fail_remediable` 仅提示。
  - `micro_exposure`：4 项 1~5 分制（`visibility_cone` 0.35、`main_flow_side` 0.30、
    `storefront_width_access` 0.20、`sun_shade_side` 0.15），缺失维度按已填权重重归一化；
    加权均分 `score` 分段线性映射到 `factor ∈ [0.75, 1.15]`（`score=1 → 0.75`、`score=3 → 1.00`、`score=5 → 1.15`）；
    未填返回 1.00。未填客流计数时，若回填了曝光评分且 `micro_exposure.apply_when_no_field_daily=true`
    （可用 `field_audit.apply_micro_exposure=False` 关闭），最终日客流按 `factor` 温和修正一次（不改校准方式）。
  - **过路客流漏斗法**（`mode="footfall_funnel"`）：输入 `daily_effective_footfall`，或
    `peak_hourly`（早/午/晚等映射或列表取有效正值均值 × 有效小时数，默认 8h，可 `effective_hours` 覆盖），
    或 `footfall_per_hour` × 有效小时数。公式：
    `Q_field,level = 日均有效过路客流 × (昭示捕捉率_level × micro_exposure_factor) × 进店转化率_level`；
    各品类漏斗率见 `config/field_audit_rules.yaml::funnel_rates`（如奶茶 6%/10%/14% 与 12%/18%/25%）。
  - **同商圈竞品小票对标法**（`mode="competitor_ticket"`）：输入 `competitor_daily_orders` +
    相对折算系数（`relative_factor` 显式数值 / low 0.70 / base 0.85 / high 1.00，默认 base）：
    `Q_field,base = 竞品日单量 × 相对折算系数 × micro_exposure_factor`，区间 = base × (1 ± 10%)。
  - 同时提供两种计数且未显式 `mode` → 默认过路客流漏斗法并提示；物业/曝光仅回填（无客流计数）→
    `mode="property_only"`，不产生 `calibration` 变化（仅在开启温和修正时乘曝光系数）。
- **接入 `estimate()`**：`field_audit` 有有效 `daily_range` 时校准方式为 `field_audit`，
  来源 `SourceRef.user("实地踩点实测数据：…")`（`kind="user"`），`relative_heat=1.0`，
  **不再乘竞争/可达修正**（`_finalize_daily_customers(skip_adjustments=True)`，避免对实测值二次扣减），
  不触发 `LOCATION_UNCALIBRATED`；`extra["field_audit"]` 输出 `property / micro_exposure / daily_range / daily_meta` 等可序列化摘要。

---

### 4.13 P2-1 多候选点位批量评估、门禁优先排序与帕累托前沿（`ria/report/ranking.py`）

- **触发**：批量筛选（`ria/ui/flows.py::screen_sites`，2–10 个候选点，默认复用缓存/mock 快照、0 网络/0 MCP 积分）、
  或通过 `PlanVersion.extra["site_ranking"]` 传入报告；`build_report` 在对比结果含 ≥2 个带 `site_name` 元数据的点位版本时也会生成简化排序摘要。
- **四维加权评分（0~100 分/维度，权重来自 `config/profile_rules.yaml::site_ranking`，每个风险偏好 4 项之和强校验 = 1.0 ± 1e-6）**：
  | 维度 | 保守 | 均衡 | 进取 | 构成（全部只消费既有 `CalcResult / RevenueEstimate / RiskItem / 逆向底线 / 蒙特卡洛 / 生命周期`，不重算财务） |
  |---|---|---|---|---|
  | 回本效率 `payback_speed` | 0.20 | 0.30 | 0.35 | `100 × clamp(T / payback, 0, 1)`，T 为风险偏好阈值（保守 24 / 均衡 36 / 进取 48 个月）；不可回本得 0；优先 `mc.payback_overall_p50`（无则静态回本） |
  | 下行安全垫 `downside_safety` | 0.45 | 0.30 | 0.20 | `0.35×(1−首年亏损概率) + 0.30×(1−现金击穿概率) + 0.20×客流安全边际映射 + 0.15×悲观净利为正`；无 mc 用净利正负/压力现金流兜底 |
  | 位置匹配度 `location_fit` | 0.15 | 0.20 | 0.20 | `0.30×客群匹配 + 0.25×时段对齐 + 0.25×竞争集聚阶段 + 0.20×校准可信度`；餐饮价格带错配扣 0.20（`scoring.price_tier_mismatch_penalty`） |
  | 资金与租金弹性 `capital_efficiency` | 0.20 | 0.20 | 0.25 | `0.30×预算内程度（超支扣分）+ 0.30×年化 ROI 映射 + 0.40×租金安全余量 (r_max−r_curr)/r_curr 映射` |
  综合分 = Σ（权重 × 维度分），0~100；输出四维细分分、扣分项、核心谈判筹码（需降租金额/比例、目标客流缺口、压力现金流、概率风险、租期覆盖比、数据核实提示）。
- **排序规则（门禁优先字典序）**：
  1. 第一排序键：门禁层级 `green_conditional (0) < blue_verify_first (1) < amber_negotiate (2) < red_blocked (3)`；
     **任何触发 `hard_kill` 红线拦截的点位，无论营收/回报分多高，都不得排在无红线点位之前**；
  2. 第二排序键：同门禁层内风险偏好加权综合分降序；
  3. 同分稳定决胜：`first_year_loss_prob` 升序 → `payback_overall_p50` 升序 → `candidate_id` 字典序（同输入 100% 确定复现）。
- **帕累托有效前沿**：三维目标 `initial_investment 越小越好`、`first_year_loss_prob 越小越好`、`monthly_net_profit 越大越好`；
  仅无红线点位可入选，只被其他无红线点位严格支配（三项不劣且至少一项严格更优）；输出 `is_pareto_optimal` 与 `dominated_by`；
  红线拦截点位永不进入前沿。`field_audit_priority` 按排名输出无红线点位的实地踩点优先级与是否需要补实地核实；
  `negotiation_points` 输出各候选点谈判筹码；结果仅为条件式优先级参考，不替用户拍板，固定附免责声明。
- **报告与 UI**：报告章节「多候选点位综合筛选与帕累托前沿（P2-1）」（排名总表、帕累托有效前沿、实地踩点优先级与核实清单、核心谈判筹码），
  写入 `ReportData.meta["site_ranking"]`；界面测算页折叠工作区可勾选 2–10 个候选点一键筛选，并展示 `ranking_pareto_figure` / `ranking_radar_figure`。

### 4.14 P2-2 租约与加盟合同生命周期（`ria/calc/lifecycle.py` + `config/contract_rules.yaml`）

- **默认关闭**：仅当 `params.extras["lease_contract"]` / `["franchise_contract"]` 传入非空映射且 `enabled` 非假时启用；
  未启用返回 `{"enabled": False, ...}`，P0/P1 既有测算、报告与旧基线数值逐位不变。阈值与默认参数全部在 `config/contract_rules.yaml`
  （年化折现率默认 8%、默认租期 36 个月、UI 预填 36 月/装修 2 月/免租 1 月/年递增 5%，可用 `RIA_CONTRACT_RULES_PATH` 重定向）。
- **开业前（t = 0）现金流**：
  ```
  pre_open_rent_burn    = max(0, 装修期月数 − 免租期月数) × monthly_rent
  pre_open_property_burn= 装修期月数 × 独立物业费（仅当免租期不免物业）
  pre_open_cash_burn    = pre_open_rent_burn + pre_open_property_burn
  剩余免租期 remaining_rent_free = max(0, 免租期月数 − 装修期月数)   # 顺延抵扣开业后前 k 个经营月基本租金（支持小数月）
  ```
- **逐月经营现金流（m = 1..lease_term_months）**：
  ```
  自然月 cal_m = ((opening_month − 1 + m − 1) mod 12) + 1
  营收 R_m = 稳态月营收 × ramp_m × season[cal_m − 1]          # 与 P1-1 淡旺季+爬坡同口径
  第 y = floor((m−1)/12) 年固定租金 = r0 × (1 + g)^y × (1 − 免租顺延抵扣比例)
  商场抽成取高：rent_m = max(固定租金, R_m × percentage_rent_rate) + 独立物业费
  有效变动成本率 v' = min(1, (月总成本 − 固定月成本) ÷ 月营收 + supply_chain_markup_pp)   # 供应链加价可选
  净现金流 CF_m = R_m × (1 − v') − 其他固定成本 − rent_m − 年度续约费(每 12 月) − 强制翻新成本(达到周期月)
  ```
  租期末月 `m = L`：若 `deposit_refundable_at_end=True`，加回 `rent_deposit`，并同时提供不含/含退押金双口径累计净收益
  （`lease_term_net_profit` / `lease_term_net_profit_with_deposit`、`ending_cashflow` / `ending_cashflow_with_deposit`）。
- **核心指标**：
  - `lifecycle_payback_month`：含递增/免租/续约/翻新/淡旺季的真实累计回本月份（按当月内线性插值；允许继续模拟至 600 个月用于估算租期外回本，仍不可回本返回 `None`）；
    `payback_within_lease = lifecycle_payback_month ≤ lease_term_months`；
  - `lease_coverage_ratio = lease_term_months / lifecycle_payback_month`（<1 表示租期内无法回本；不可回本为 `None`）；
    `post_payback_profit_months = lease_term_months − lifecycle_payback_month`（租期内回本后的盈利窗口，否则取 0）；
  - `peak_operating_deficit`（租期内最大累计经营现金负缺口）、`peak_total_cash_need = 初始投入 + 开业前空烧 + 经营谷底缺口`；
  - **NPV**：月折现率 `r_m = (1 + r_annual)^(1/12) − 1`，`NPV = Σ_{t=0..L} CF_t / (1 + r_m)^t`（`CF_0 = −(初始投入 + 开业前空烧)`；租期末含退押金）；
    现金流序列先按 2 位小数取整后再折现，便于手算复核（与逐月手算误差 < 0.01 元）；
  - **IRR**：纯标准库二分法求月 IRR `r_m*`（在 `[-0.9999, 1000]` 稳健扩界，200 次迭代），年化 `(1 + r_m*)^12 − 1`；
    现金流全负/全正或无实根安全返回 `None`（不抛 `ValueError / ZeroDivisionError`），并写 `irr_note`。
- **4 类合同风险码（P2 新增，风险库 26 → 30 类）**：见 §7 风险表 `LEASE_SHORTER_THAN_PAYBACK`、`RENT_ESCALATION_SQUEEZE`、
  `PRE_OPEN_CASH_BURN_HIGH`、`FRANCHISE_CONTRACT_TRAP`（阈值在 `config/contract_rules.yaml::lease_risks / franchise_risks`）。
- **报告与 UI**：报告章节「租约与加盟合同生命周期（P2-2）」+ `meta["lifecycle_cashflow"]`（总表 + 年度汇总表）；
  测算页折叠面板预填行业参考（36 个月/装修 2 月/免租 1 月/递增 5% 等），可配置递增、免租、抽成取高、续约费、翻新、押金退还与供应链加价。

### 4.15 P2-3 投后实绩回流、四维偏差归因与经验贝叶斯自校准（`ria/revenue/calibration_feedback.py`）

- **存储**：`ria/plans/schema.py` 新增第 4 张表 `store_actuals`（`actual_id / plan_id / version_id / month(YYYYMM) / operating_days /
  actual_daily_customers / actual_aov / actual_monthly_revenue / actual_delivery_share / actual_material_cost / actual_fixed_cost /
  actual_monthly_total_cost / actual_monthly_net_profit / notes / created_at / extra_json`，`UNIQUE(version_id, month)`，随 plans/versions 级联删除）；
  `PlanService.record_actual(...)`（同版本同月重复默认中文拒绝，`replace=True` 受控更新）、`list_actuals(plan_id=None, version_id=None)`、
  `delete_actual(actual_id)`；**`ria/plans/` 不 import revenue/report/calc**，仅存储与输入校验，不重算财务公式。
- **四维利润偏差精确归因（`attribute_profit_variance`）**：
  记预测稳态量 `(Q0, P0, d0, R0, v0, F0, Π0)`（来自 `CalcResult` / `RevenueEstimate`）、实绩量 `(Q1, P1, d1, R1, v1, F1, Π1)`；
  `v0 = (C0 − F0)/R0`，`v1 = (C1 − F1)/R1`（未回填 `actual_fixed_cost` 时按 `F1=F0` 假设，把成本差异归入变动成本率，不编造拆分）：
  ```
  ΔΠ_Q      = (Q1·d1 − Q0·d0) · P0 · (1 − v0)             # 客流与营业天数
  ΔΠ_P      = (Q1·d1) · (P1 − P0) · (1 − v0)             # 客单价
  ΔΠ_v      = −R1 · (v1 − v0)                             # 变动成本率（食材/佣金/包材波动）
  ΔΠ_F      = −(F1 − F0)                                  # 固定成本（租金/人工/水电超支或节省）
  ΔΠ_struct = (R1 − Q1·P1·d1) · (1 − v0)                  # 双渠道/满减/营收口径差
  ΔΠ_cons   = (Π1 − (R1−C1)) + (Π0 − [R0(1−v0)−F0])       # 口径闭合调整项（实绩/预测自洽时为 0）
  ```
  恒等式：`ΔΠ_Q + ΔΠ_P + ΔΠ_v + ΔΠ_F + ΔΠ_struct + ΔΠ_cons = Π1 − Π0`（残差 < 0.01 元）；同步输出
  `revenue_mape / customers_mape / profit_mape`、`bias_direction`（`over_predicted` 模型高估 / `under_predicted` 模型低估 / `aligned`，
  容差 `aligned_tolerance=0.05`）、`within_predicted_interval`（实绩营收是否在预测区间内）、`dominant_factor / diagnosis` 中文诊断。
- **经验贝叶斯自校准（`compute_empirical_calibration`）**：对同品类实绩/预测营收比值取中位数 `θ̂`，
  ```
  θ_cal = clamp( n/(n+k) · θ̂ + k/(n+k) · 1.0, clamp_min=0.60, clamp_max=1.50 )     # 默认 k=6
  ```
  n=1 时仅温和收缩（偏移约 14%），n=6 收缩 50%，n=12 权重 2/3；样本数 ≥ 3（`min_records_for_suggestion`）才展示全局建议按钮；
  **默认不自动生效**（`applied=False`、`effective_factor=1.0`、`persisted=False`），必须显式 `confirmed=True` 才返回
  `applied=True` 与 `effective_factor`，并带 `SourceRef.user("投后实绩经验贝叶斯校准（经用户确认生效）")`；绝不静默改写 YAML/全局配置。
- **实绩转真实参考店（`actual_to_reference_store`）**：取该版本近 m 个稳态月（默认 3 个月，`actuals_window_months`）实绩均值：
  `daily_customers = mean(actual_daily_customers)`、`average_order_value = mean(actual_aov)`、`monthly_revenue = mean(actual_monthly_revenue)`，
  `traffic_index` 取原 `SiteSnapshot` 日均指数（`snapshot_traffic_index`，同口径），生成标准 `ReferenceStore`（`store_name` 带「投后实绩参考店」，
  `SourceRef.user`）；可直接传入 `estimate(..., reference_store=ref)` 走最高优先级 `reference_store` 校准；需用户显式确认后使用。
- **报告与 UI**：报告章节「投后实绩复盘与四维偏差归因（P2-3）」+ `meta["actuals_review"]`；版本历史页
  「投后实绩回填与预测复盘（P2-3）」可录入/删除月度实绩、查看预测 vs 实绩与归因瀑布图、≥3 条后确认经验贝叶斯建议、
  一键写回 `calc_ref_*` 参考店输入供新选址复用。

## 5. 场景模板（T3：`config/scenarios.yaml` → `ria/scenarios/templates.py`）

`build_plan_draft(store_type, profile)` 用模板默认值补齐 `PlanDraft`（不落库、不调用位置/计算）：
用户已有值优先；缺失时用模板 base 填充 `store_type/area_sqm/monthly_rent/average_salary/franchise_fee`；
`slots` 中用户值 `user_provided`，模板默认 `ai_inferred_unconfirmed`（必须经用户确认才进 `confirmed_payload`）。
模板占位点位 `SiteSpec(id="template-<type>-site", extra={"placeholder": True})` 仅表示店型/围栏建议，需由位置层解析真实候选点替换。

| 维度 | 商场店（mall） | 社区店（community） |
|---|---|---|
| 位置范围 | 商圈 AOI（aoiId）；无 AOI 可用中心点 + 1km | 500m–1km 圆形围栏（默认 800m） |
| 面积 | 40–80㎡（默认 60） | 30–60㎡（默认 45） |
| 月租金 | 8,000–20,000（默认 12,000） | 3,000–9,000（默认 5,500） |
| 人均月薪 | 4,500–7,000（默认 5,500） | 3,800–5,500（默认 4,500） |
| 员工数 | 4–6（默认 5） | 2–4（默认 3） |
| 押金月数 | 2–4（默认 3） | 2–4（默认 3） |
| 装修单价 | 1,200–2,200（默认 1,600 元/㎡） | 800–1,700（默认 1,200 元/㎡） |
| 加盟费 | 5–12 万（默认 8 万） | 4–10 万（默认 7 万） |
| 设备采购 | 6–14 万（默认 10 万） | 4–9 万（默认 6 万） |
| 首批物料 / 其他一次性 | 1–2.5 万（默认 1.5 万）/ 1.5–3 万（默认 2 万） | 0.5–1.5 万（默认 0.8 万）/ 0.8–1.8 万（默认 1.2 万） |
| 水电 / 其他月度 | 1,800–4,000（默认 2,600）/ 2,000–5,000（默认 3,000） | 1,000–2,800（默认 1,800）/ 1,200–3,500（默认 2,200） |
| 食材成本率 | 0.33–0.38（默认 0.35） | 0.31–0.36（默认 0.33） |
| 营业天数 | 28–31（默认 30） | 28–31（默认 30） |
| 竞争参考 | 密度 10–20、数量 30–60/1km | 密度 2.5–7、数量 5–15/800m |
| 营业时段 / 高峰 | 10:00–22:00；11–13、17–20 | 07:00–22:00；07–09、11–13、17–20 |
| 外卖占比假设 | 0.15–0.35（默认 0.25） | 0.30–0.50（默认 0.40） |

> 全部金额/区间均为**可编辑的模型假设（示例参考值）**，逐项带 `source` 与 `note`；不是官方统计或真实报价，
> 使用前须向商场招商、房东、品牌方与当地招聘渠道核实。`street`（街边店）无模板，`get_template("street")` 抛中文 `RiaValidationError`。
> 模板的 `build_plan_draft().params` 中 `daily_customers = average_order_value = 0`，由位置模型/用户填写。

---

## 6. 画像规则表（T6：`config/profile_rules.yaml::rules` → `ria/report/rules.py::apply_profile_rules`）

规则是确定性的（同输入 → 同输出），只调整「建议参数」供 T1 重算，**不重新计算任何财务数字**；
每条输出 `AppliedRule(rule, label, field, before, after, reason, severity, source)`，
`source` 指向「画像规则配置 `config/profile_rules.yaml`」+ 配置项路径。执行顺序：预算 → 经验 → 在店程度 → 风险偏好。

| rule | 触发画像 | 影响字段 | 调整前 → 调整后 | 严重级 | 配置项 |
|---|---|---|---|---|---|
| `budget_sync` | `profile.budget` 有值且 ≠ `params.budget` | `budget` | 原值 → 画像预算 | info | `rules.budget` |
| `budget_over` | 传入 `calc` 且 初始投入 > 预算 | `total_initial_investment`（记录对比） | 初始投入 → 预算 | 超支 ≥20% → high，否则 medium | `rules.budget.over_budget_directions`、`risks.budget_over_high_ratio` |
| `cash_reserve_reminder` | `working_capital` < 预算 × 15% | `working_capital`（只提醒，不改值） | 原值 → 原值 | medium | `rules.budget.cash_reserve_ratio` |
| `first_time_ramp_months` | `experience=first_time` | `ramp_months` | max(现值, 0) → 3 | info | `rules.experience.first_time.ramp_months` |
| `first_time_ramp_start_ratio` | `experience=first_time` | `ramp_start_ratio` | min(现值, 0.5) → 0.5 | info | `...ramp_start_ratio` |
| `first_time_capture_advisory` | `experience=first_time` | `capture_rate`（提示参数） | — → 0.9 | info | `...capture_rate_advisory_ratio` |
| `experienced_streamlined` | `experience=experienced` | —（沿用参数） | — → — | info | `rules.experience.experienced` |
| `full_time_no_manager_cost` | `involvement=full_time` | `monthly_manager_cost` | 现值 → 0 | info | `rules.involvement.full_time.monthly_manager_cost_target` |
| `part_time_manager_cost` | `involvement=part_time` | `monthly_manager_cost` | max(现值, 3,600) | medium | `rules.involvement.part_time`（6,000 × 0.6） |
| `managed_manager_cost` | `involvement=managed` | `monthly_manager_cost` | max(现值, 6,000) | medium | `rules.involvement.managed`（6,000 × 1.0） |
| `conservative_pessimistic_traffic` | `risk_preference=conservative` | `pessimistic_traffic_multiplier` | 0.8 → 0.75 | medium | `rules.risk_preference.conservative` |
| `conservative_pessimistic_material` | `risk_preference=conservative` | `pessimistic_material_delta` | 0.02 → 0.03 | medium | 同上 |
| `conservative_payback_threshold` | `risk_preference=conservative` | `payback_threshold_months`（记录阈值） | 36 → 24 | medium | `risks.payback_threshold_months.conservative` |
| `balanced_pessimistic_display` | `risk_preference=balanced` | `pessimistic_scenario_display` | — → True | info | `rules.risk_preference.balanced` |
| `aggressive_pessimistic_display` | `risk_preference=aggressive` | `pessimistic_scenario_display` | — → True | info | `rules.risk_preference.aggressive` |

- 未知枚举值跳过该组规则并写入 `ProfileRuleOutcome.warnings`；不修改入参（返回新的 `CostParams` 副本）。
- 推荐顺序（T6 提示）：`apply_profile_rules(profile, params)` → 用 `outcome.params` 重算 `estimate` / `compute` → `build_report`。
  报告不会用规则调整后的参数覆盖已保存 `calc` 的数字。
- 预算超支的 `budget_over` 规则需要传入 `calc`（可选关键字参数）；不传时由 `evaluate_risks`（`BUDGET_OVER`）覆盖。

---

## 7. 风险规则表（T6：`config/profile_rules.yaml::risks` → `ria/report/risks.py::evaluate_risks`）

阈值全部在 `config/profile_rules.yaml::risks`（改 YAML 即改行为，代码不硬编码阈值）；输出按严重级 `high → medium → low` 排序（同级保持规则顺序）。
共 **30 类**风险码（P1 时为 26 类，P2 新增 4 类合同风险；`config/profile_rules.yaml::risks.severities` 给出默认严重级；`COST_DEFAULTS_USED` 为 R3 新增，
`PRICE_TIER_MISMATCH / AUDIENCE_MISMATCH / TIME_SLOT_MISMATCH / SELF_CANNIBALIZATION / CLAIM_OVER_OPTIMISTIC` 为 P0 新增，
`CAPACITY_EXCEEDED / SEASONAL_CASH_CRUNCH / PROPERTY_COMPLIANCE_BLOCK / HIGH_LOSS_PROBABILITY / CASH_CRUNCH_PROB_HIGH` 为 P1 新增；`LEASE_SHORTER_THAN_PAYBACK / RENT_ESCALATION_SQUEEZE / PRE_OPEN_CASH_BURN_HIGH / FRANCHISE_CONTRACT_TRAP` 为 P2 新增；常量 `ria/report/risks.py::RISK_CODES`）。

| code | 严重级 | 触发条件 | 核实建议（suggestion 要点） |
|---|---|---|---|
| `PESSIMISTIC_NEGATIVE_PROFIT` | high | 悲观情景 `monthly_net_profit < 0` | 用工作日/周末实测客流验证悲观客流；确认租金/人工可下调空间 |
| `BUDGET_OVER` | medium（超支 ≥20% → high） | `calc.budget_status=="over"` 或 初始投入 > 预算（预算取 `calc.budget` → `profile.budget` → `params.budget`） | 缩面积 / 换店型 / 压装修 / 谈租金押金；确认是否预留流动资金 |
| `PAYBACK_EXCEEDS_THRESHOLD` | 保守 high；均衡/进取 medium | max(静态回本, 累计回本月) > 阈值（保守 24 / 均衡 36 / 进取 48，默认 36） | 实测客流复核收入；谈降租金/装修或缩面积 |
| `PAYBACK_UNRECOVERABLE` | high | `payback_months`（或累计回本月）为 `None` | 优先核实收入端与固定成本，或降低投入规模 |
| `BREAK_EVEN_ABOVE_MEDIAN` | high | 保本日客流 > 预估中位日客流（`revenue.daily_customers.base`，否则中性情景） | 核实日客流校准依据；确认租金/人工能否压缩 |
| `BREAK_EVEN_ABOVE_PESSIMISTIC` | medium | 中位 ≥ 保本 > 预估悲观日客流（`revenue.daily_customers.low`，否则悲观情景） | 分时段实测验证悲观客流；准备淡季成本压缩方案 |
| `NEGATIVE_MONTHLY_CASHFLOW` | high | 稳态 `monthly_net_profit < 0` | 压降固定成本（租金/人工/店长费）或提高客单价 |
| `WORKING_CAPITAL_LOW` | medium | `working_capital` < `fixed_monthly_costs` × 3 个月 | 预留不少于 3 个月固定成本的流动资金；确认押金/转让费节奏 |
| `RENT_RATIO_HIGH` | medium（≥20% → high） | 月租金 ÷ 月营收 ≥ 15% | 谈租金/免租期/递增条款，或改租更低点位；用租售比复核 |
| `COST_ITEM_MISSING` | medium | `monthly_rent` ≤ 0（value=`monthly_rent`）；`employees` ≤ 0 或 `average_salary` ≤ 0（value=`labor`） | 补当地实际租金/人工（含社保）后重算 |
| `COMPETITION_HIGH` | medium（密度 ≥12 家/km² 或数量 ≥40 → high） | 密度 ≥ 6 家/km² 或 同类点位数量 ≥ 20 家（快照缺失则跳过） | 同时段实地数同类门店、排队与出杯/翻台速度 |
| `SNAPSHOT_MISSING` | medium | `snapshot is None`，或快照既无 `daily_traffic` 又无 `uv_index` | 重新获取点位快照（确认统计月份与围栏/AOI 参数） |
| `LOCATION_UNCALIBRATED` | medium | `revenue.calibration == "uncalibrated"` | 补参考店（日客流/指数/客单价）或用品类基准重新校准 |
| `MOCK_DATA` | medium | snapshot / revenue / calc 任一来源 `is_mock=True`（含 `snapshot.site.is_mock`） | 配置云睿 MCP 并切换 `LOCATION_PROVIDER=mcp` 重新取数，或实地计数 |
| `UNCONFIRMED_FIELDS` | medium | `unconfirmed_fields` 非空 | 逐项确认或修改 AI 推断字段后再生成最终版本 |
| `COST_DEFAULTS_USED` | medium | 参数底值来自表单示例默认值：`CostParams.extras["defaults_used"]` 为真（`params` 未携带该标记时回落 `calc.params_snapshot["extras"]["defaults_used"]`；`ria/report/risks.py::defaults_used_flag`） | 按实际加盟合同、租金/押金报价、装修与设备报价、当地人工行情逐项核实，并在测算页勾选「成本参数来源核对」后重新测算（`defaults_used=False` 后该风险消失） |
| `PRICE_TIER_MISMATCH` | medium | `revenue.extra["price_tier_fit"]["mismatch"]` 为真（客单价锚点 > 商圈期望餐饮消费 ×1.6 或 > 80% 消费累积上限） | 按实际菜单与周边同类门店实收客单价核实；必要时调整产品/价格带或更换更匹配客群的商圈 |
| `AUDIENCE_MISMATCH` | medium（得分 <0.30 → high） | `revenue.extra["audience_fit"]["score"] < 0.45`（`risks.audience.medium_below` / `high_below`） | 复核年龄结构/餐饮偏好/TGI 与目标客群假设；调整品类定位或更换更匹配客群的点位 |
| `TIME_SLOT_MISMATCH` | medium（对齐率 <0.55 → high） | `revenue.extra["time_slot_fit"]` 为 `status="ok"` 且 `alignment_ratio < 0.75`；`insufficient_hours`（采样 <4 小时或覆盖率 <0.30）**不触发** | 核实早/午/晚各时段实地客流与营业时间；调整营业时段/产品结构或更换点位 |
| `SELF_CANNIBALIZATION` | high（500m 内 ≥1 家）；medium（仅 1000m 内 ≥2 家） | `revenue.extra["self_cannibalization"]`（同品牌近距门店扫描；品牌为占位词不触发） | 核实加盟合同区域保护半径与品牌已开门店/规划门店；取得品牌方书面确认后再签约 |
| `CLAIM_OVER_OPTIMISTIC` | medium | `CostParams.extras["franchise_claim"]` 存在且 `evaluate_franchise_claim` 判定过度乐观（宣称月营收 > 模型高档区间，或宣称回本 < 乐观情景回本 ×0.85） | 要求品牌方提供 3 家普通（非标杆）门店近 6 个月真实 POS 流水与水电单，并以实地客流/实际报价自行重算 |
| `PROPERTY_COMPLIANCE_BLOCK` | high | 实地踩点物业必检项（消防/排烟/电力/上下水等）存在不可整改硬伤（`revenue.extra["field_audit"]["property"]["blocked"]` 或直接从 params/snapshot 回填重算） | 先向物业/品牌工程确认能否整改并取得书面确认，或更换满足硬性条件的点位后重算 |
| `CAPACITY_EXCEEDED` | high（中位 > Qmax）；medium（仅高档 > Qmax） | `revenue.extra["capacity"]["exceeded"]` 为 `base` / `high_only`（`Q_max = min(面积 × c_sqm, 员工 × c_emp)`） | 核对面积与排班能否承接客流（增员/动线/预点单），或缩面积/调店型/下调客流假设；必要时开启 `cap_at_capacity` 封顶 |
| `SEASONAL_CASH_CRUNCH` | high（配置可调） | `params.extras["seasonality"]` 启用且淡旺季 + 爬坡逐月现金流的 `peak_operating_deficit > working_capital × risks.seasonality.trough_deficit_ratio(1.0)` | 预留不低于缺口的流动资金、避开淡季开业、谈免租期/缓交租金、淡季压缩排班与营销后重算 |
| `HIGH_LOSS_PROBABILITY` | medium（≥40% → high） | 蒙特卡洛（默认 2,000 次/固定种子）`first_year_loss_prob ≥ risks.monte_carlo.loss_prob_medium(0.25)`；高阈值 `loss_prob_high(0.40)` | 核实客流/客单价与固定成本假设，按模拟结果预留现金缓冲并优先谈降租/缩面积；模拟概率基于假设分布 |
| `CASH_CRUNCH_PROB_HIGH` | medium（≥50% → high） | 蒙特卡洛 `cash_crunch_prob ≥ risks.monte_carlo.cash_crunch_prob_medium(0.30)`；高阈值 `cash_crunch_prob_high(0.50)` | 提高流动资金预留（覆盖模拟现金缺口高位），分批投入/谈免租期/压缩淡季开支 |
| `LEASE_SHORTER_THAN_PAYBACK` | high（租期内未回本/覆盖比 <1.0）；medium（回本后剩余租期 < 6 个月） | 生命周期模块启用且 `lease_coverage_ratio < 1.0` / 不可回本（high）或 `post_payback_profit_months < lease_risks.min_post_payback_profit_months(6)`（medium） | 争取更长租期/续租优先权/租金上限，谈免租期/递增率/押金与装修投入，或降初始投入/换点位后重算 |
| `RENT_ESCALATION_SQUEEZE` | medium（末年净利转负 → high） | 租约递增/抽成取高/续约费导致末年固定租金较首年上涨 ≥ 15%（`escalation_rent_increase_medium`）或末年净利率较首年下降 ≥ 5pp（`margin_drop_medium_pp`）或抽成取高触发/末年转负 | 谈低年递增或设租金上限、核对抽成基数（含外卖/折扣/税费）与保底条款，按末年口径重评回本与安全垫 |
| `PRE_OPEN_CASH_BURN_HIGH` | medium（叠加经营缺口击穿流动资金 → high） | 装修期超免租期导致开业前空烧 ≥ 流动资金 × 30%（`pre_open_burn_wc_ratio_medium`），或空烧 + 经营谷底缺口 > 流动资金（`pre_open_total_gap_breach_high`） | 对齐装修期与免租期、谈租金递延/押金分期，并预留覆盖空烧 + 经营谷底缺口的流动资金 |
| `FRANCHISE_CONTRACT_TRAP` | medium（授权期 < 回本期或 ≥2 项硬伤 → high） | 加盟合同启用且存在：授权期短于生命周期回本、无区域保护或半径 < 500m、供应链加价 ≥ 4pp、强制翻新成本 > 4 个月稳态净利、不可退还品牌押金 ≥ 2 个月租金等 | 逐条核对加盟合同（授权期/续期、区域保护、供货价与加价上限、翻新周期/成本、押金退还条件），取得书面补充协议后再签约 |

- 每条 `RiskItem` 含 `code / title / severity / evidence / message / suggestion / value / source`；
  不修改入参，兼容契约对象与字典；`params=None` 时回落 `calc.params_snapshot`。
- **`COST_DEFAULTS_USED` 与报告联动（R3）**：`defaults_used_flag(params, calc)` 为真时，`build_report` 会
  ① 在 `ReportData.assumptions` 追加一条 `field="defaults_used"`、`source=SourceRef.assumption("参数来源：表单示例默认值（需按实际核实）")`
  的假设（文案取 `config/profile_rules.yaml::advice.defaults_used.assumption_text`）；② 在「数据来源与假设附录」加入「参数来源声明（R3）：…」；
  ③ 写 `ReportData.meta["defaults_used"]=True`；同时风险清单出现 `COST_DEFAULTS_USED`、成本明细来源显示「参数表单值（初始为示例默认值，需按实际核实）」。
  T1 引擎侧来源标注见 §2.1；界面「成本参数来源核对」勾选（`defaults_used=False`）后以上声明与风险均消失。
- 回本阈值：保守 24 / 均衡 36 / 进取 48 个月（`risks.payback_threshold_months`）；画像为空用 `default`（36）。
- **最坏现金需求**（`ria/report/advice.py::worst_case_cash_need`）= 初始投入 + `max(0, −悲观月净利) × 6` 个月
  （`advice.pessimistic_cash_gap_months`）；**最值得先核实的三件事**由风险驱动、不足 3 条用 `advice.default_verifications` 补齐。
- 措辞：禁止绝对化（`FORBIDDEN_ABSOLUTE_WORDS = 保证/稳赚/一定赚钱/肯定赚/包赚/必然/绝对`），外部文本（含对比表
  列标签/行标签/单元格/差值与其 `to_dict()` 结构化输出，D6 修复）统一经 `soften_absolute_wording` 软化：
  先做上下文替换（「不是保证值」→「不构成承诺」、「无法保证」→「无法承诺」等，避免「不是承诺值」这类别扭表达），
  再做词面替换（`保证(?!金)` 保护「加盟保证金/履约金」行业术语）；结论为条件式表述（「在当前假设下…」「若月租金能谈到…」），不替用户拍板。
- 免责声明固定（`ria/report/advice.py::DISCLAIMER`）：含「不构成投资建议」与模型局限说明。
- 报告标题（D5 修复，`ria/report/builder.py::_resolve_report_subject`）：`params.brand_name` → `profile.brand` → `profile.category`
  逐级取首个非空且**非占位词**的值（占位集合含：待定 / 未定 / 还没定 / 没想好 / 暂未确定 / 待确认 / 暂无 / 无 / 未知 / TBD / TBA / NA / N/A / none / null，
  忽略空白与中英文标点差异）；全部缺失/占位时回退 `餐饮项目`。即品牌写「待定」、品类为「奶茶」→ 标题「奶茶 开店投资分析报告」；
  真实品牌（如「CoCo都可」「7-11」）原样保留；`meta["report_subject"]` 记录取值。

### 7.1 三层决策门禁（`config/profile_rules.yaml::risk_tiers` → `ria/report/risks.py::classify_risk_tiers`）

- 全部 30 类风险码 100% 映射到三层（无遗漏；P1 时为 26 类，P2 新增 4 类均按 high/medium 分流）：**🔴 红线拦截 `hard_kill`**、**🟡 可谈判优化 `negotiable`**、**🔵 前置核实 `verify_required`**；
  部分码按 severity 分流（`severity_codes`）：`RENT_RATIO_HIGH`（high→红线 / medium→可谈判）、`SELF_CANNIBALIZATION`、`TIME_SLOT_MISMATCH`、`AUDIENCE_MISMATCH` 同理；
  P1 新增：`PROPERTY_COMPLIANCE_BLOCK` 无条件入红线；`CAPACITY_EXCEEDED / SEASONAL_CASH_CRUNCH / HIGH_LOSS_PROBABILITY / CASH_CRUNCH_PROB_HIGH` 的 high 入红线、medium 入可谈判。
  P2 新增：`LEASE_SHORTER_THAN_PAYBACK / RENT_ESCALATION_SQUEEZE / PRE_OPEN_CASH_BURN_HIGH / FRANCHISE_CONTRACT_TRAP` 的 high 入红线、medium 入可谈判。
- 门禁状态优先级：`red_blocked`（存在 hard_kill）> `amber_negotiate`（存在 negotiable）> `blue_verify_first`（存在 verify_required）> `green_conditional`。
- 输出写入 `ReportData.meta["decision_gate"]`（`gate_status / gate_label / gate_text / counts / hard_kill / negotiable / verify_required / tier_labels`），
  并在报告「风险与核实清单」追加「决策门禁（三层）」表与摘要句（Markdown 含 `决策门禁（三层）`）。

### 7.2 逆向保本与现金存活月数（`ria/report/reverse_stress.py`）

设稳态月营收 `R`、变动成本率 `v`（食材+税费+平台佣金+品牌权益金，由 `(monthly_total_cost − fixed_monthly_costs) / monthly_revenue` 反推，与 `compute()` 口径一致）、
月贡献毛利 `M = R(1−v)`、固定成本（不含租金）`F0`、初始投入（不含租金押金）`I0`、押金月数 `d`、目标回本 `T`（按风险偏好取 `risks.payback_threshold_months`：保守 24 / 均衡 36 / 进取 48）：

- **最大可承受月租金（含押金联动）**：`r_max = (T·(M − F0) − I0) ÷ (T + d)`；若 `r_max ≤ 0` 或 `M − F0 ≤ 0` → `None` + 中文说明「即使免租…」；
  同时给出 `rent_gap = max(0, 当前租金 − r_max)`、`rent_cut_pct`。把 `r_max` 代回 `compute()` 的静态回本与 `T` 偏差 < 0.01 个月（AC-7）。
- **目标回本所需最低日客流**：`Q_target = (F_total + I_total ÷ T) ÷ (days × AOV × (1−v))`；
  **客流安全边际** = `(Q_base − Q_break_even) ÷ Q_base`（负值表示中位预估低于保本线）。
- **低谷期现金存活月数**：压力营收系数 `α = 0.60`（`config/profile_rules.yaml::reverse_stress.stress_revenue_ratio`）；
  压力月净现金流 `CF = R·α·(1−v) − F_total`；若 `CF < 0`：`流动资金存活月数 = working_capital ÷ (−CF)`，
  `含预算缓冲 = (working_capital + budget_remaining) ÷ (−CF)`；`CF ≥ 0` 则标注「该压力情景下无月度现金净流出」。
- 输出写入 `ReportData.meta["reverse_stress"]`，并在报告「回本与保本」追加「逆向底线与安全边际（P0-4）」表（含来源 `[S#]`）。

### 7.3 品牌方招商话术核验（`evaluate_franchise_claim`）

- 输入：`CostParams.extras["franchise_claim"]`（可选 `daily_customers / monthly_revenue / payback_months / source_note`；仅给日客流时按 `日客流 × AOV × 营业天数` 折算月营收）。
- 输出：宣称月营收、相对模型中位/高档偏离倍数（`ratio_vs_base / ratio_vs_high`）、隐含月坪效（`声称月营收 ÷ 面积`）、
  对比模型乐观情景回本；当宣称月营收 > 模型高档区间 或 宣称回本 < 乐观回本 × 0.85（`franchise_claim.payback_ratio`）→ 触发 `CLAIM_OVER_OPTIMISTIC`。
- 报告「风险与核实清单」追加「招商口径核验（照妖镜）」表与尽调要求（3 家普通门店近 6 个月真实 POS 流水与水电单），
  `ReportData.meta["franchise_claim"]` 记录结构化结果；所有文案经 `soften_absolute_wording`（禁用词 0 命中）。
- 界面：测算页「招商口径核验（可选）」三个输入（宣称日客流/月营收/回本月数）→ 写入 `params.extras["franchise_claim"]`（仅对照，不进入确定性测算）。

### 7.4 淡旺季 + 爬坡期现金流时间轴（`ria/calc/cashflow.py::simulate_cashflow_timeline`）

- 触发：`params.extras["seasonality"]` 启用（`enabled=True`，或提供 `opening_month` / `curve`）；确定性测算口径不变，
  时间轴为独立纯函数输出（报告 `meta["cashflow_timeline"]` + 「淡旺季与爬坡期现金流（P1-1）」表；界面测算页展示）。
- 口径：
  ```
  自然月 cal_month = ((opening_month − 1 + m − 1) mod 12) + 1
  当月营收 = 稳态月营收 × ramp_m × seasonality_curve[cal_month − 1]
  变动成本率 = (monthly_total_cost − fixed_monthly_costs) ÷ monthly_revenue   # 与引擎一致
  净现金流 = 当月营收 × (1 − 变动成本率) − 固定月成本
  ```
  - 季节系数来自 `config/category_profiles.yaml::seasonality_curve`（7 个品类各 12 个月，**算术均值 = 1.0，误差 < 1e-4**；
    如奶茶 `[0.72,0.78,0.90,1.02,1.15,1.24,1.28,1.25,1.08,0.96,0.84,0.78]`），可由 `extras["seasonality"]["curve"]` 覆盖（同样校验均值）。
  - 输出：`monthly_series`（前 `horizon_months=36` 个月的营收/净现金流/累计经营/累计现金流）、`seasonal_payback_month`
    （含爬坡+淡旺季累计回本，按当月内线性插值，最长 `PAYBACK_HORIZON_MONTHS=600`）、
    `peak_operating_deficit`（前 36 个月内最大累计经营现金负缺口）、`trough_month` / `trough_calendar_month`、
    `working_capital_breached`（缺口 > 流动资金 → 触发 `SEASONAL_CASH_CRUNCH`）。
  - 校验：曲线长度≠12 / 非正数 / 均值≠1.0、`opening_month` 非 1~12 整数、`working_capital<0` → 中文 `RiaValidationError`。

### 7.5 蒙特卡洛概率模拟（`ria/calc/montecarlo.py::run_monte_carlo`）

- **默认触发方式**：报告生成（`build_report`）与界面测算页默认开启（`config/profile_rules.yaml::monte_carlo.enabled_default=true`，
  2,000 次、`seed=20270102`，纯标准库 `random.Random`，同输入同种子逐位可复现，实测 ~20ms < 80ms 目标）；
  可用 `params.extras["monte_carlo"]["enabled"]=False` 关闭。`evaluate_risks()` 低层不隐式计算：
  传入 `monte_carlo=结果` 时计算概率风险，或 `params.extras["monte_carlo"]["enabled"]=True` 时自动计算（保持旧演示/单测口径不变）。
- **联合抽样变量**（默认值在 `monte_carlo.variables`）：
  | 变量 | 分布 | 默认范围 | 耦合 |
  |---|---|---|---|
  | 日客流 Q | `triangular(low, high, mode=base)` | `RevenueEstimate.daily_customers`；无则参数基准 × [0.75, 1.25] | 驱动变量 |
  | 客单价 P | `triangular(low, high, mode=base)` | `average_order_value`；无则基准 × [0.90, 1.10] | 独立 |
  | 食材成本率 | `triangular(base−0.03, base+0.04, base)` 截断 [0.05, 0.90] | `material_cost_ratio` | 与客流负向微耦合：低于 base 时按缺口上浮最多 +0.02 |
  | 初始投入超支 κ | `triangular(1.00, 1.18, 1.05)`（可关闭 `initial_overrun=False`） | 装修/设备超支现实假设 | 独立 |
  | 外卖订单占比（双渠道启用时） | `triangular(base±0.08, base)` 夹紧 [0,1] | `channel_model.delivery_share` | 联动有效佣金率与营收系数 |
- **单次试验计算**：复用与引擎一致的固定月成本/变动成本率（`var_base=(月总成本−固定成本)/月营收`，
  拆出食材率与外卖有效佣金率后重组），首年 12 个月逐月计入爬坡系数与可选季节系数，最大累计经营现金缺口以 12 个月为窗；
  回本周期在爬坡期内逐月模拟、其后按稳态线性外推（超 600 月或稳态净利 ≤ 0 记为不可回本）。
- **输出**（`ReportData.meta["monte_carlo"]`）：`profit_p10/p50/p90`、`monthly_loss_prob`、
  `first_year_profit_p10/p50/p90`、`first_year_loss_prob`、`payback_p10/p50/p90`、`unrecoverable_prob`、
  `payback_within_threshold_prob`（按画像回本阈值：保守 24 / 均衡 36 / 进取 48）、`cash_crunch_prob`、
  `histogram` / `histograms`（分箱计数与占比，UI 只渲染）、`assumptions`（带 `SourceRef`）、`note`。
- **风险联动**：`HIGH_LOSS_PROBABILITY`（首年亏损概率 ≥ 25% medium / ≥ 40% high）与
  `CASH_CRUNCH_PROB_HIGH`（击穿概率 ≥ 30% medium / ≥ 50% high）；报告「三情景」后追加
  「概率压力测试（蒙特卡洛 2,000 次模拟）」表，固定注明「模拟概率基于所设分布假设，不是真实发生概率，不构成投资建议」。

---

---

## 8. 默认值与配置来源（均为示例参考，需按当地实际核实）

| 配置文件 | 作用 | 负责 | 说明 |
|---|---|---|---|
| `config/cost_defaults.yaml` | 41 个成本项默认值、行业经验参考区间（`items.*.range`）、来源说明、`default_depreciable_asset_keys` | T1 | 默认值必须与 `CostParams` 一致；参考区间为**离线整理的行业经验示例**，不是权威统计；`store_type_defaults` 为空（店型差异在 `scenarios.yaml`） |
| `config/scenarios.yaml` | 商场店/社区店场景模板（14 个数值区间 + 6 个结构段落 + 来源） | T3 | 全部 `kind=assumption` 模型假设；可编辑；非真实报价 |
| `config/profile_rules.yaml` | 画像规则与风险阈值、三层门禁映射（`risk_tiers`）、逆向压力参数（`reverse_stress`）、招商核验比例（`franchise_claim`）、P1 产能/季节/蒙特卡洛阈值（`risks.capacity / risks.seasonality / risks.monte_carlo`、`monte_carlo` 分布与开关）、P2-1 多点位排序权重与评分映射（`site_ranking`，含 `batch 2–10` 与帕累托目标）、结论建议参数、`advice.defaults_used` 声明文案 | T6 | 阈值/数值全部在 YAML；`risks.severities` 给出 30 个风险码默认严重级（含 P0 5 类 + P1 5 类 + P2 4 类）；`risk_tiers` 覆盖全部 30 类并给出 4 种门禁状态文案；`site_ranking.weights` 每个风险偏好 4 项之和强校验 = 1.0 ± 1e-6；`monte_carlo.n_trials=2000 / seed=20270102 / enabled_default=true`、分布参数、直方图分箱；`advice.default_verifications` 不含禁用词 |
| `config/category_profiles.yaml` | P0-2 品类客群画像与主营时段 + P1-1 各品类 `channel_defaults`（外卖占比/外卖客单价系数/外卖佣金率/单均包材/骑行参考面积）、`capacity`（每㎡/每人日产能上限）、`seasonality_curve`（12 个月季节系数，均值 = 1.0） | T3（`ria/revenue/fit.py` / `channels.py`） | 全部为**示例假设配置**；权重与阈值在 `DEFAULT_MODEL_CONFIG`（`audience_* / time_slot_*`）；P1 参数可由 `params.extras["channel_model"]` / `["seasonality"]` / `["capacity"]` 覆盖 |
| `config/field_audit_rules.yaml` | P1-3 实地踩点规则：`property_checks`（必检项/适用品类/是否一票否决）、`micro_exposure`（4 项 1~5 分权重与 [0.75,1.15] 映射）、`funnel_rates`（7 品类昭示捕捉率/进店转化率）、`competitor_ticket`（相对折算系数 0.70/0.85/1.00 与 ±10% 区间） | T3（`ria/revenue/field_audit.py`） | 全部为示例假设；路径可用 `RIA_FIELD_AUDIT_RULES_PATH` 重定向；物业项缺失配置时用模块内置兜底 |
| `config/contract_rules.yaml` | P2-2 租约/加盟合同生命周期默认参数（折现率 8%、租期 36 个月、UI 预填 36/装修 2/免租 1/递增 5%）、合同风险阈值（`lease_risks / franchise_risks`）与 P2-3 经验贝叶斯参数（`calibration_feedback`：k=6、夹紧 [0.60,1.50]、样本门槛 3、窗口 3 个月） | T1（`ria/calc/lifecycle.py`）、T3（`calibration_feedback.py`） | 全部为示例假设；路径可用 `RIA_CONTRACT_RULES_PATH` 重定向；未启用合同时不参与计算 |
| `config/location_codes.yaml` | 餐饮/购物分类代码子集 + 中文别名 + 来源/验证标注 | T2 | 仅 `050300`（探测实测）与 `060101`（HTML 官方示例）标 `verified: true`；品牌代码未收录（不臆造） |
| `ria/revenue/benchmarks.py` | 品类基准日客流/客单价区间、模型默认系数（含 P0：`peer_*`、`district_*`、`audience_*`、`time_slot_*`、`price_tier_*`、`competition_demand_*`、`agglomeration_*`、`self_cannibalization_*`） | T3 | 代码内配置（`CATEGORY_BENCHMARKS`、`DEFAULT_MODEL_CONFIG`），可被 `extras.revenue_model` 覆盖；`peer_index_densities` / `peer_month` 为非数值覆盖键（`NON_NUMERIC_OVERRIDE_KEYS`） |

**旧 API 回归基线**（`tests/unit/test_calc_legacy.py`、`python3 main.py`）：
初始投入 305,000；月营收 81,000；月成本 63,850；月净利 17,150；静态回本 17.7843 个月；
月 ROI 5.62% / 年化 67.48%；保本日客流 101.1396 → 102；月保本营收 54,615.38；
预算 300,000 超支 5,000；三情景净利 29,624 / 17,150 / 5,324，回本 10.2957 / 17.7843 / 57.2878。

**与旧版的有意差异**（T1 清单 7/8，详见 `docs/notes/T1.md` 第 6 节）：
1. 参数校验更严格（面积=0、客单价=0、食材率=0、负金额、非整数员工数一律中文报错）；
2. 敏感性档位改为围绕基准自适应（基准 150 → 90/120/150/180/210），不再写死 80–200；
3. 保本失败分支的 `message` 由英文改中文（字段集合不变）；旧 `assess_budget` 状态文案仍为 `Within Budget` / `Over Budget`；
4. 旧 API 数值结果在默认参数下**无变化**。

---

## 9. 已知局限与使用边界

1. **不保证收益、不构成投资建议**：所有输出是基于输入假设的确定性推算与估算区间，不是承诺或预测；
   报告与界面固定展示免责声明，禁用「保证/稳赚/一定赚钱」类措辞。
2. **非实时**：位置数据是月级 / 月均天级 / 月均小时级统计，不是实时客流；统计月份由 `RIA_DATA_MONTH` 指定（默认 202609）。
3. **指数不是人数**：`daily_traffic / hourly_traffic / uv_index` 为相对指数（真实 MCP 量级约 10^4~10^6），
   不能跨统计范围直接比较，也不能直接当人数；只有通过同口径参考店或显式锚点才能换算成客流假设。
4. **默认未校准**：没有参考店/同口径锚点时相对热度 = 1.0，日客流仅由品类基准（示例配置）×竞争/可达修正得到，
   不确定性较高；报告会给出 `LOCATION_UNCALIBRATED` 风险与未校准警告。
5. **锚点尺度问题**：品类内置配置锚点（500~800）来自小尺度样例，默认不生效（`use_category_anchor=True` 才 opt-in）；
   显式锚点必须与候选点指数同口径同尺度（如参考店日均指数 / 同城均值），否则相对热度会被 clamp（0.2~5.0）而失真。
   **P0 补充**：`peer_relative` / `district_relative` 属**半校准**（未绑定真实参考店，弹性 0.45、相对热度夹紧 0.55~1.85、±18% 不确定区间），
   适合点位横向对比排序，单点绝对客流仍需参考店或实地计数核实；单点默认仍为 `uncalibrated`（D1 防呆底线）。
   客群匹配度修正默认仅诊断提示（`enable_audience_adjustment=False`），显式 opt-in 后才以 [0.90,1.10] 温和系数乘入日客流。
6. **样本与口径限制**：品类基准、成本参考区间、场景模板、画像规则阈值均为**示例/模型假设**（离线整理），
   不是官方统计或当地真实报价；mock 夹具由 HTML `verified-data` 与 2026-12-29 只读探测节选重建，非真实门店数据。
7. **mock 数据声明**：`LOCATION_PROVIDER=mock`（默认）下全部位置数据 `is_mock=True`；
   界面/报告必须显示「示例数据（mock）」徽标，不得当作真实 MCP 数据展示。
8. **模型简化与 P1 增强边界**：默认（未开启 P1 开关）月营收 = 日客流 × 客单价 × 营业天数；
   开启 `channel_model` 后拆分堂食/外卖（佣金仅外卖营收、包材按外卖单量，产能上限默认仅诊断）；
   开启 `seasonality` 后提供淡旺季 + 爬坡逐月现金流时间轴（不折现）；
   蒙特卡洛为概率压力参考（纯标准库、固定种子、输入分布假设，非真实发生概率、不构成投资建议）；
   变动成本按营收比例（含双渠道有效佣金率）；固定成本按月定额；折旧仅直线法；
   敏感性为单因素局部扰动，三情景只改客流与食材率；最坏现金需求按悲观月净利 × 6 个月估算。
9. **参考店口径假设**：参考店 `traffic_index` 视为「日均指数」（与 `snapshot_traffic_index` 同口径）；
   若用户给的是工作日指数或其它口径，结果会偏差（`calibration_note` 已注明）。
10. **`dining_consumption_level` 桶键**：T2 夹具为价格段桶键（0-49/50-99/…），P0-2 起优先按价格区间桶解析（期望餐饮消费/低高占比/等效 tilt/80% 累积上限）；仅当该键为 high/low 标签或无桶数据时回落 `consumption_level`。
11. **规则与数字的一致性**：画像规则只产出建议参数与解释，不自动改已保存版本；需上层按
    `apply_profile_rules` → 重算 → `build_report` 的顺序使用，报告中的规则记录与 `calc` 数字才对应同一组参数。
    界面展示/记录用 `apply_profile_rules(profile, params, calc=calc)`（含 `budget_over`），计算本身用不带 `calc` 的规则（R4，与报告一致）。
12. **模板占位点位**：`build_plan_draft` 的占位点位不是真实候选点；演示/生产流程须用位置层解析真实候选点替换。
13. **成本参数初始为示例默认值（`defaults_used`）**：界面/CLI 模板默认的成本参数来自示例默认值/示例基线，**不是**用户逐项核实的实际报价；
    在核对前会以 `CostParams.extras["defaults_used"]=True` 标注（来源为 assumption「参数表单值（初始为示例默认值，需按实际核实）」、
    风险 `COST_DEFAULTS_USED`、报告附录「参数来源声明」）。勾选界面核对项（或调用方显式设 `defaults_used=False`）后才视为用户已核对口径；
    因此未核对时的测算结论只能用于演示与量级判断，决策前必须按当地合同/报价核实。
14. **默认 0 口径（D3 修复后）**：`daily_customers` / `average_order_value` 默认 0，由位置营收区间（T3 品类基准 × 消费画像，或同口径参考店/用户
    显式锚点）提供；`compute` 仅在提供有效 `revenue_inputs` 时允许 `params.average_order_value == 0`，否则仍按「客单价必须大于 0」拒绝，
    界面会提示先查询点位快照或手工填写日客流/客单价。没有位置营收区间时不能仅凭模板参数完成测算。

15. **P1 双渠道/产能/淡旺季默认关闭**：`channel_model.enabled=False`、`cap_at_capacity=False`、未填 `seasonality` 时与 P0 口径逐位一致；
    双渠道佣金/包材只在 `channel_model.enabled=True` 时联动；产能 `Q_max` 始终给出只读诊断（缺面积/员工则不计算）；
    淡旺季现金流为独立时间轴，不改写 `CalcResult` 的稳态月数字。
16. **蒙特卡洛为概率参考而非预测**：抽样分布、初始投入超支系数与阈值均为配置化示例假设；
    固定种子（默认 20270102）保证复现；模拟概率基于输入假设，不代表真实发生概率，也不构成投资建议；
    报告/界面固定展示该口径提示，禁用绝对化措辞 0 命中。
17. **实地踩点数据由用户回填**：物业检查、微观曝光评分、过路客流/竞品小票计数为用户实测输入（`SourceRef.kind="user"`），
    漏斗转化率/曝光映射/竞品折算系数为示例假设（`config/field_audit_rules.yaml`）；`field_audit` 校准优先级仅低于参考店，
    实测口径不再重复乘竞争/可达修正；无客流计数时的曝光温和修正仅作用一次（[0.75, 1.15]）。物业硬伤一票否决
    不因租金低/营收高绕过；`rider_access` 失败仅作关键风险提示，不等同于红线硬伤。

18. **P2 合同生命周期默认关闭**：未提供 `lease_contract` / `franchise_contract` 或 `enabled=False` 时返回 `enabled=False`，不改变 P0/P1 既有结果；
    生命周期现金流为确定性逐月推算（不折现经营决策、不含融资/所得税/资产残值），租期外回本估算沿用末年租金递增假设（无续约重谈），
    所有合同条款与阈值均为示例/回填假设，需按真实租约与加盟合同文本核实；不可退还品牌押金与强制翻新等条款须取得书面确认。
19. **P2 排序结果仅条件式优先级**：四维权重、评分映射、集聚阶段得分与校准可信度均为可配置示例假设；
    帕累托前沿仅在无红线点位中判定，红线拦截点位永不进入前沿且永远排在无红线点位之后；排序不替用户拍板、不构成投资建议；
    批量筛选上限 2–10 个候选点，真实 MCP 模式仅复用已缓存快照（不自动追加调用/积分）。
20. **P2 投后实绩与自校准边界**：实绩由用户回填（POS/小票/账单），未提供 `actual_fixed_cost` 时按预测固定成本不变假设把成本差异归入变动成本率；
    四维归因含营收结构项与口径闭合调整项（恒等式残差 < 0.01 元）；经验贝叶斯系数为收缩建议（默认 k=6、夹紧 [0.60,1.50]），
    未经用户显式确认不生效、不改写全局 YAML；实绩转参考店取近 3 个稳态月均值且 traffic_index 沿用原快照指数，
    若原快照指数口径/月份尺度不一致会失真；需用户确认后用于新选址。
