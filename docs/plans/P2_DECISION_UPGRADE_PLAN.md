# P2 决策链路改造计划与验收指标

> 状态：**已实施并通过验收（2027-01-02，见 docs/ACCEPTANCE.md §11 与 docs/notes/P2.md）**
> 日期：2027-01-02  
> 前置基线：P0 + P1 及复核整改已完成（`main@4544ba1` + P1 复核补丁；全量测试 1,123 passed、覆盖率 88%、`scripts/smoke.sh` 6/6 PASS）  
> 适用范围：`ria/calc/`、`ria/revenue/`、`ria/plans/`、`ria/report/`、`ria/ui/`、`config/`、`scripts/demo.py` 及对应测试与文档  
> 关联文档：`docs/plans/P0_DECISION_UPGRADE_PLAN.md`、`docs/plans/P1_DECISION_UPGRADE_PLAN.md`、`docs/notes/P0.md`、`docs/notes/P1.md`、`docs/ARCHITECTURE.md`、`docs/MODEL.md`、`ria/contracts.py`

---

## 1. 改造背景与业务定位

P0 解决了「宏观/中观位置特征进入营收模型、供需分母竞争、三层门禁/逆向保本/招商核验」的断点；P1 补齐了「双渠道单店 UE（堂食 + 外卖）、产能上限、淡旺季现金流、蒙特卡洛概率压力测试与线下实地踩点回填闭环」。

在此基础上，面向预算 10–150 万元的餐饮加盟商（以及同时评估多点位或开第 2–3 家店的进阶加盟商），从**「能算清一家店」升级到「选出最优店 + 看穿合同深坑 + 越用越准的数据飞轮」**，仍存在最后 **3 个关键业务断点**：

| 断点 | 当前实现局限 | 对标行业标杆做法 |
|---|---|---|
| **1. 多候选点位缺统一筛选与帕累托决策矩阵** | `estimate_batch()` 仅输出 `peer_relative` 营收区间，用户需逐点手工配置与保存，再用 `PlanService.compare()` 仅看 2–3 个版本的静态差值；缺少「2–10 个候选点批量评估 → 硬红线前置过滤 → 风险偏好加权综合评分 → 帕累托最优前沿 + 租金谈判优先级排序」能力。 | 瑞幸、霸王茶姬、CARTO、SiteZeus 采用「批量漏斗初筛（一票否决硬红线）→ 风险调整后多准则打分 → 帕累托最优 TOP3 → 实地踩点优先级与房租底价单」流水线。 |
| **2. 租约与加盟合同生命周期风险未量化** | 当前测算（含 P1 淡旺季与蒙特卡洛）假设租期内月租金恒定、未计入装修免租期差额空烧、未校验租期是否短于回本周期、未量化商场「保底租金与营业额抽点取高」、未结构化核查加盟续约费/强制翻新/供应链溢价/区域保护等真实签约深坑。 | 百胜、麦当劳、头部茶饮加盟评估均基于 36–60 个月完整租约生命周期现金流核算 **NPV / IRR / 租期覆盖比（Lease Coverage Ratio）**，并将租期短于回本期与合同隐蔽条款纳入一票否决或谈判清单。 |
| **3. 投后实绩无沉淀，模型停留在静态假设** | 门店开业后的真实 POS 流水、日单量、外卖占比、食材率与租金没有回流通道，无法度量预测与实绩的偏差（MAPE / Bias / 区间命中率）与归因拆解，也无法反哺下一家新店或本地基准库形成数据飞轮。 | 美团袋鼠参谋、麦当劳/瑞幸内部选址平台的核心壁垒在于「投前快照 → 投后实绩回填 → 四维偏差归因（客流/客单/变动率/固定费）→ 经审核的经验贝叶斯自校准与真实参考店池沉淀」。 |

---

## 2. 架构约束与兼容性底线

P2 改造严格守住项目既有架构红线与分层依赖方向：

1. **零破坏冻结契约（`ria/contracts.py`）与分层依赖**：
   - `ria/contracts.py` 保持只读不改；新增合同参数、生命周期现金流、多点位排序矩阵、投后复盘诊断全部落入 `CostParams.extras["lease_contract" / "franchise_contract"]`、`ReportData.meta["lifecycle_cashflow" / "site_ranking" / "actuals_review"]` 或纯函数结构化字典；
   - **严格遵守模块依赖方向**（`ui → {agent, location, revenue, plans, report} → calc → contracts`）：
     - `ria/plans/` 仅扩展 SQLite `store_actuals` 表与只读存取接口，**不 import `ria.revenue` / `ria.report` / `ria.calc`**，不在存储层重算财务公式；
     - 多点位综合评分、帕累托前沿与合同风险全部放在 `ria/report/`（消费已有 `CalcResult` / `RevenueEstimate` / `RiskItem` / `monte_carlo`）；
     - 租约生命周期现金流与 NPV/IRR 放在 `ria/calc/lifecycle.py`（纯标准库，不依赖 `report`/`plans`/`ui`）；
     - 投后实绩归因与经验贝叶斯收缩放在 `ria/revenue/calibration_feedback.py`（纯函数，仅依赖 `contracts`/`benchmarks`）。
2. **零新增第三方重依赖**：IRR 求解（二分 + 牛顿混合收敛）、NPV 折现、帕累托前沿判定、四维方差归因、经验贝叶斯收缩全部使用 Python 标准库（`math`），`pyproject.toml` / `uv.lock` / `requirements.txt` 保持不变。
3. **100% 向后兼容旧基线与 P0/P1 行为**：
   - 未提供 `lease_contract` / `franchise_contract` / `store_actuals` 时，`python3 main.py` 与 P0/P1 全部 1,123 条既有测试数值 **0 偏差**；
   - 投后自校准严格遵守「用户确认门禁」：仅产出带 `SourceRef` 与样本量说明的建议校准因子或候选 `ReferenceStore`，**必须经用户显式确认后**才参与下一轮预测，绝不静默改写全局 YAML 配置。
4. **合规与禁用词零命中**：
   - 多点位排序、合同体检、投后复盘报告段落全部通过 `soften_absolute_wording` 且 `FORBIDDEN_ABSOLUTE_WORDS` **0 命中**；
   - 排序结果仅给条件式优先级与核实筹码，**不替用户拍板**，固定保留「不构成投资建议」与「指数不是人数、非实时」；
   - 离线默认模式 0 外网请求、0 MCP 积分消耗。

---

## 3. 分模块详细改造方案

### 3.1 P2-1：多候选点位批量评估与风险偏好加权决策矩阵

#### 设计要点

1. **配置化权重与评分维度（`config/profile_rules.yaml::site_ranking`）**
   按 `risk_preference`（`conservative` / `balanced` / `aggressive`）配置四维权重（强校验权重之和 = 1.0 ± 1e-6）：

   | 维度 | 指标构成（全部来自既有测算/模拟结果，不重算财务） | 保守权重 | 均衡权重 | 进取权重 |
   |---|---|---|---|---|
   | **回本效率（`payback_speed`）** | 全样本无条件回本 `payback_overall_p50`（或静态回本）相对风险偏好阈值 $T$ 的比率；不可回本得 0 | 0.20 | 0.30 | 0.35 |
   | **下行安全垫（`downside_safety`）** | 蒙特卡洛 `1 - first_year_loss_prob`、`1 - cash_crunch_prob`、客流安全边际 `safety_margin_pct`、悲观净利正负 | 0.45 | 0.30 | 0.20 |
   | **位置匹配度（`location_fit`）** | `audience_fit.score`、`time_slot_fit.alignment_ratio`、价格带是否错配、竞争负荷、校准可信度等级（`reference_store`/`field_audit` 加分，`uncalibrated` 降权提示） | 0.15 | 0.20 | 0.20 |
   | **资金与租金弹性（`capital_efficiency`）** | 初始投入占预算比（超支扣分）、年化 ROI、租金安全余量 `(r_max - r_curr) / r_curr` | 0.20 | 0.20 | 0.25 |

2. **新增纯函数模块 `ria/report/ranking.py`**
   - **`score_candidate(...) -> dict`**：对单个已评估候选点（`site/label, profile, params, revenue, calc, risks, gate, reverse_stress, monte_carlo, lifecycle`）计算 0–100 综合分与四维细分分、可解释扣分项、核心谈判筹码（如「需降租 X 元/月」或「需补流动资金 Y 元」）。
   - **`rank_candidates(candidates, profile, *, config=None) -> dict`**：
     - **门禁优先字典序（Gate-First Lexicographic Ordering）**：
       - 第一排序键：门禁层级优先级 `green_conditional (0) < blue_verify_first (1) < amber_negotiate (2) < red_blocked (3)`（**任何触发 `hard_kill` 红线拦截的点位，无论营收/回报分多高，都不得排在无红线点位之前**）；
       - 第二排序键：同门禁层内按风险偏好加权综合分降序；
       - 同分稳定决胜：按 `first_year_loss_prob` 升序、`payback_overall_p50` 升序、`candidate_id` 字典序，确保 100% 确定性可复现。
     - **帕累托有效前沿（`pareto_frontier`）**：在「`initial_investment` 越小越好、`first_year_loss_prob` 越小越好、`monthly_net_profit` 越大越好」三维目标空间中，精确识别所有不被其他无红线点位严格支配的候选点（`is_pareto_optimal: bool` 与 `dominated_by: list[str]`）。
     - **批量筛选编排（`screen_sites` 放在 `ria/ui/flows.py` 与 `scripts/demo.py` 复用）**：接受 2–10 个 `(SiteSnapshot, CostParams)`，先统一调用 `estimate_batch()` 完成同城/同批 `peer_relative` 校准（保持面积密度归一化），再批量 `apply_profile_rules → compute → evaluate_risks → evaluate_reverse_stress → run_monte_carlo → rank_candidates`，输出可直接渲染的「候选点综合排名总表 + 帕累托散点图数据 + 实地踩点优先级清单」。

3. **报告与 UI 集成**
   - `ria/report/builder.py`：当传入 `site_ranking`（或对比包含 ≥ 2 个点位版本）时，在「方案对比」章节输出「多候选点位综合筛选与帕累托前沿（P2-1）」表与条件式优先核实排序；
   - `ria/ui/charts.py`：新增 `ranking_pareto_figure()`（初始投入 vs 稳态月净利气泡图，气泡颜色 = 门禁色红/黄/蓝/绿，星标标注帕累托前沿）与 `ranking_radar_figure()`（TOP3 四维对比）；
   - `ria/ui/views_calc.py`：新增「多候选点位一键批量筛选（P2-1）」折叠工作区（可勾选已保存候选列表中的 2–5 个点位一键跑批量评估与排序）。

#### 涉及文件
- 新增：`ria/report/ranking.py`；
- 修改：`config/profile_rules.yaml`、`ria/report/builder.py`、`ria/ui/flows.py`、`ria/ui/charts.py`、`ria/ui/views_calc.py`。

---

### 3.2 P2-2：租约与加盟合同生命周期建模（递增租金 / 免租期 / NPV / IRR / 合同风控）

#### 设计要点

1. **新增配置文件 `config/contract_rules.yaml`**
   集中管理所有合同风控阈值与折现假设（零硬编码，带 `SourceRef.assumption`）：
   - `discount_rate_annual`：默认 `0.08`（年化 8% 资金机会成本，用于 NPV 折现，可由用户覆盖）；
   - `lease_risks`：
     - `min_post_payback_profit_months`：默认 `6`（回本后在租期内至少应留出 6 个月盈利窗口，否则提示租期过短）；
     - `escalation_margin_drop_medium` / `high`：末年租金相对首年涨幅 ≥ 15% 或末年净利率较首年下降 ≥ 5pp 触发 `medium`，末年稳态净利转负升 `high`；
     - `pre_open_burn_wc_ratio_medium` / `high`：装修期净空烧租金占流动资金 ≥ 30% 触发 `medium`，叠加经营缺口击穿流动资金升 `high`；
   - `franchise_risks`：
     - `min_protection_radius_m`：默认 `500`（明确标示无区域保护或保护半径 < 500m 标 `medium`，叠加已有近距同品牌升 `high`）；
     - `supply_chain_markup_warn_pp`：强制供应链加价导致食材率高于同类参考 ≥ 4pp 触发警告；
     - `renovation_cost_profit_months_warn`：强制翻新成本 > 4 个月稳态净利触发警告；
     - `deposit_non_refundable_warn`：不可退还履约保证金（变相加盟费）触发提示。

2. **新增纯函数模块 `ria/calc/lifecycle.py`（纯标准库，确定性）**
   - **`normalize_lease_contract(raw) -> dict`** 与 **`normalize_franchise_contract(raw) -> dict`**：容错解析 `params.extras["lease_contract"]` 与 `params.extras["franchise_contract"]`（未提供或 `enabled=False` 时返回 `enabled=False`，不改变 P0/P1 既有计算路径）。
   - **`simulate_lifecycle_cashflow(calc, params, *, lease_contract=None, franchise_contract=None, seasonality_curve=None, opening_month=1, category_key=None, discount_rate_annual=None) -> dict`**：
     - **开业前现金流（$t = 0$）**：
       - 初始投入 $I_0$ + 装修期净空烧租金 `pre_open_rent_burn = max(0, pre_open_decoration_months - rent_free_months) × monthly_rent` + 开业前独立物业费（若免租不免物业）；
       - 若免租期长于装修期，剩余 `remaining_rent_free = rent_free_months - pre_open_decoration_months` 顺延抵扣开业前 $k$ 个经营月的基本租金（精确按小数月折算）。
     - **逐月经营现金流（$m = 1 \dots \text{lease\_term\_months}$）**：
       - 当月营收 $R_m = R_{\text{steady}} \times \text{ramp}_m \times \text{season}_{cal\_m}$；
       - 第 $y = \lfloor (m-1)/12 \rfloor$ 年的固定租金 $r_m = r_0 \times (1 + g)^y$（支持免租顺延扣减与按年递增率 $g$）；
       - 若配置了商场扣点租金 `percentage_rent_rate = p_{\text{rent}}`，当月实际租金为 `max(r_m, R_m × p_rent)`（真实还原商场「保底与抽成取高」条款！）；
       - 变动成本率叠加供应链溢价 `supply_chain_markup_pp`（若填写）；
       - 每年第 12 个月扣减年度加盟管理/续约费 `annual_renewal_fee`；达到 `mandatory_renovation_cycle_months` 时扣减 `renovation_cost`；
       - 租期末月（$m = L$）：若 `deposit_refundable_at_end=True`，加回 `rent_deposit`（并单独提供「不含退押金」与「含退押金」两套期末累计净收益口径，透明防误导）。
     - **核心生命周期输出指标**：
       - `lifecycle_payback_month`（含递增/免租/续约/翻新/淡旺季的真实累计回本月份，超过租期或不可回本返回 `None` 并标注 `payback_within_lease: bool`）；
       - `lease_coverage_ratio = lease_term_months / lifecycle_payback_month`（`< 1.0` 表示租期内回不了本）；
       - `post_payback_profit_months = lease_term_months - lifecycle_payback_month`（租期内真正落袋盈利的月数）；
       - `lease_term_net_profit`（完整租期累计净收益，含/不含期末退押金双口径）；
       - `npv`（月折现率 $r_m = (1 + r_{\text{annual}})^{1/12} - 1$ 折现后的净现值）；
       - `irr_annual`（纯标准库稳健二分法求解月 IRR 再年化 $(1 + \text{irr}_m)^{12} - 1$，现金流全负或全正或无实根时安全返回 `None`）；
       - `peak_total_cash_need`（含初始投入 + 装修空烧 + 经营谷底的峰值总资金需求）与 `peak_operating_deficit`。

3. **风险规则与三层门禁扩展（26 → 30 类，100% 映射）**
   在 `ria/report/risks.py` 与 `config/profile_rules.yaml` 新增 4 类合同风险码：

   | 新增风险码 | 默认严重级 | 门禁归属 | 触发条件 |
   |---|---|---|---|
   | `LEASE_SHORTER_THAN_PAYBACK` | `high`（剩余盈利期 < 6 月为 `medium`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 生命周期真实回本周期 > 租期（`lease_coverage_ratio < 1.0` 或不可回本），或回本后剩余租期 < 6 个月 |
   | `RENT_ESCALATION_SQUEEZE` | `medium`（末年稳态净利转负 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 租金逐年递增或商场保底抽成取高导致末年净利率大幅挤压或转负 |
   | `PRE_OPEN_CASH_BURN_HIGH` | `medium`（叠加经营缺口击穿流动资金 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 装修筹备期超过免租期导致开业前空烧租金过高（≥ 流动资金 30%）或导致总缺口击穿流动资金 |
   | `FRANCHISE_CONTRACT_TRAP` | `medium`（授权期 < 回本期或多重硬伤 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 加盟授权短于回本期、无区域保护、强制供应链高溢价、高额强制翻新或不可退还高额保证金 |

#### 涉及文件
- 新增：`config/contract_rules.yaml`、`ria/calc/lifecycle.py`；
- 修改：`ria/calc/__init__.py`、`config/profile_rules.yaml`、`ria/report/risks.py`、`ria/report/builder.py`、`ria/ui/flows.py`、`ria/ui/charts.py`、`ria/ui/views_calc.py`、`ria/ui/views_report.py`。

---

### 3.3 P2-3：投后实绩回流、四维偏差归因与经验贝叶斯自校准闭环

#### 设计要点

1. **SQLite 方案库增量扩展（`ria/plans/schema.py` & `ria/plans/service.py`）**
   - 在 `SCHEMA_SQL` 幂等追加第 4 张表 `store_actuals`（不影响既有 3 张表、不改旧方法签名）：
     ```sql
     CREATE TABLE IF NOT EXISTS store_actuals (
         actual_id                 TEXT PRIMARY KEY,
         plan_id                   TEXT NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
         version_id                TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
         month                     TEXT NOT NULL,          -- YYYYMM，同一 version + month 唯一
         operating_days            REAL NOT NULL DEFAULT 30.0,
         actual_daily_customers    REAL NOT NULL,
         actual_aov                REAL NOT NULL,
         actual_monthly_revenue    REAL NOT NULL,
         actual_delivery_share     REAL,                   -- 可选：实际外卖占比
         actual_material_cost      REAL,                   -- 可选：实际月食材成本
         actual_fixed_cost         REAL,                   -- 可选：实际月固定成本
         actual_monthly_total_cost REAL NOT NULL,
         actual_monthly_net_profit REAL NOT NULL,
         notes                     TEXT NOT NULL DEFAULT '',
         created_at                TEXT NOT NULL,
         extra_json                TEXT NOT NULL DEFAULT '{}',
         UNIQUE (version_id, month)
     );
     ```
   - `PlanService` 新增 3 个纯存储方法：`record_actual(...) -> dict`、`list_actuals(plan_id=None, version_id=None) -> list[dict]`、`delete_actual(actual_id) -> bool`（参数校验非法报中文 `RiaValidationError`，不存在报 `RiaNotFoundError`）。

2. **新增纯函数模块 `ria/revenue/calibration_feedback.py`**
   - **四维利润偏差精确归因（`attribute_profit_variance(predicted_calc, predicted_revenue, actual)`）**：
     记预测稳态量 $(Q_0, P_0, d_0, R_0 = Q_0 P_0 d_0, v_0, F_0, \Pi_0 = R_0(1-v_0)-F_0)$ 与实绩量 $(Q_1, P_1, d_1, R_1, v_1, F_1, \Pi_1 = R_1(1-v_1)-F_1)$，采用精确拉氏/帕氏对称链式分解（保证 4 项偏差之和严格等于 $\Pi_1 - \Pi_0$，恒等式误差 **< 0.01 元**）：
     1. **客流与营业天数偏差贡献**：$\Delta \Pi_Q = (Q_1 d_1 - Q_0 d_0) \cdot P_0 \cdot (1 - v_0)$；
     2. **客单价偏差贡献**：$\Delta \Pi_P = Q_1 d_1 \cdot (P_1 - P_0) \cdot (1 - v_0)$（若实绩总营收与 $Q_1 P_1 d_1$ 存在双渠道/满减差额，计入营收结构交互项保证闭合）；
     3. **变动成本率偏差贡献**：$\Delta \Pi_v = -R_1 \cdot (v_1 - v_0)$（食材率/外卖佣金/包材波动影响）；
     4. **固定成本偏差贡献**：$\Delta \Pi_F = -(F_1 - F_0)$（租金/人工/水电超支或节省）。
     - 同步输出：`revenue_mape`、`customers_mape`、`bias_direction`（`over_predicted` / `under_predicted` / `aligned`）、`within_predicted_interval`（实绩营收是否落在预测 `[low, high]` 区间内）与中文诊断结论（如「偏差主因在客流低估 18%，而非食材率」）。
   - **经验贝叶斯自校准与真实参考店转化（`compute_empirical_calibration(...)` & `actual_to_reference_store(...)`）**：
     - 对同一品类下积累的 $n$ 条实绩记录计算实测与预测比值中位数/均值 $\hat{\theta}$ 与样本离散度；
     - 采用经验贝叶斯收缩公式（防小样本过拟合）：
       $$\theta_{\text{cal}} = \frac{n}{n + k} \cdot \hat{\theta} + \frac{k}{n + k} \cdot 1.0$$
       其中收缩强度 $k$ 配置化（默认 $k = 6$，$n = 1$ 时仅温和收缩 14%，$n = 6$ 时收缩 50%，并夹紧到安全范围 `[0.60, 1.50]`）；
     - 输出带 `SourceRef.user("投后实绩经验贝叶斯校准（经用户确认生效）")` 的建议校准包，**默认不自动生效**，需在 UI/参数中由用户显式勾选确认；
     - `actual_to_reference_store(version, actuals)`：将已开业门店实绩（取近 $m$ 个稳态月均值）与该店原 `SiteSnapshot` 日均客流指数打包为标准 `ReferenceStore`，一键用于评估下一家新候选点的 `reference_store` 最高优先级校准！

3. **UI 与 Demo 集成**
   - `ria/ui/views_history.py`：新增「投后实绩回填与预测复盘（P2-3）」面板（录入月度真实流水/单量/成本 → 展示「预测区间 vs 实绩」对比表 + 四维偏差归因瀑布图 → 一键生成「我的真实参考店」写回 `calc_ref_*` 供新选址复用）；
   - `scripts/demo.py`：新增 P2 演示步骤（10–12 步）：① 多候选点位批量评估与帕累托排名；② 3 年租约递增 + 免租期 + NPV/IRR 生命周期体检；③ 模拟开业后 3 个月实绩回填 → 四维偏差归因 → 反哺新点位参考店校准闭环。

#### 涉及文件
- 新增：`ria/revenue/calibration_feedback.py`；
- 修改：`ria/plans/schema.py`、`ria/plans/service.py`、`ria/ui/flows.py`、`ria/ui/charts.py`、`ria/ui/views_history.py`、`ria/report/builder.py`、`scripts/demo.py`。

---

## 4. 风险码与门禁映射增量（P2 新增 4 类 → 共 30 类）

| 新增风险码 | 默认严重级 | 门禁归属 | 触发条件 |
|---|---|---|---|
| `LEASE_SHORTER_THAN_PAYBACK` | `high`（仅剩余盈利期 < 6 月为 `medium`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 生命周期真实回本周期超过租约期限，或回本后租期剩余不足 6 个月 |
| `RENT_ESCALATION_SQUEEZE` | `medium`（末年稳态净利转负 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 年租金递增或商场抽成保底取高导致租期后半段净利被显著挤压或转负 |
| `PRE_OPEN_CASH_BURN_HIGH` | `medium`（叠加经营缺口击穿流动资金 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 装修期长于免租期导致开业前空烧现金过高或触发资金链击穿 |
| `FRANCHISE_CONTRACT_TRAP` | `medium`（授权短于回本期或多重硬伤 → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 无区域保护、加盟授权期短于回本期、强制供应链高溢价、强制翻新成本过高或不可退还高额保证金 |

---

## 5. 实施波次与排期

| 波次 | 范围 | 核心交付物 | 前置依赖 | 阶段自检 |
|---|---|---|---|---|
| **Wave A** | P2-2 租约与加盟合同生命周期建模 | `config/contract_rules.yaml`、`ria/calc/lifecycle.py`、`ria/calc/__init__.py`、`config/profile_rules.yaml`（4 类新风险码）、`ria/report/risks.py`、对应单测 | 无 | `pytest tests/unit/test_calc_lifecycle.py tests/unit/test_report_p2_risks.py` 全绿 |
| **Wave B** | P2-1 多点位批量排序与帕累托决策矩阵 + P2-3 SQLite 实绩表与归因/自校准引擎 | `ria/report/ranking.py`、`ria/plans/schema.py`、`ria/plans/service.py`、`ria/revenue/calibration_feedback.py`、`ria/report/builder.py`、对应单测 | Wave A | `pytest tests/unit/test_report_ranking.py tests/unit/test_plans_actuals.py tests/unit/test_revenue_calibration_feedback.py` 全绿 |
| **Wave C** | UI 透出（多点位筛选/合同生命周期/投后复盘）+ Demo 联动 + 文档定稿 + 全量验收 | `ria/ui/{flows,charts,views_calc,views_report,views_history}.py`、`scripts/demo.py`、`docs/{MODEL,DEMO,ARCHITECTURE,ACCEPTANCE}.md`、`docs/notes/P2.md`、`tests/ui/test_app_p2.py`、`tests/acceptance/test_acceptance_p2_decision.py` | Wave B | 全量 `pytest` + 覆盖率 + `bash scripts/smoke.sh` 6/6 PASS |

---

## 6. P2 量化验收指标（Acceptance Criteria）

### 6.1 业务模型与决策准确性验收（P2-AC-1 ~ P2-AC-8）

| 编号 | 验收项 | 量化通过标准 | 验证载体 |
|---|---|---|---|
| **P2-AC-1** | 门禁优先排序与帕累托前沿正确性 | ① 触发 `red_blocked`（如消防硬伤或不可回本）的高收益点位，排名**严格落后于**无红线点位；② 同门禁层按 `conservative / balanced / aggressive` 权重（配置之和 = 1.0）打分排序，保守模式下低亏损概率点位得分优势大于进取模式；③ 帕累托前沿判定精确满足支配关系（无被严格支配点混入前沿、无前沿点漏判）；④ 同输入确定性 100% 复现。 | `tests/unit/test_report_ranking.py` |
| **P2-AC-2** | 租约递增、免租期与商场抽点保底精度 | ① 装修 2 个月 + 免租 1 个月 → `pre_open_rent_burn == 1 × monthly_rent`；免租 3 个月 + 装修 1 个月 → 前 2 个经营月免基本租金；② 年递增 6% 下第 2 年月租精确等于 `r0 × 1.06`、第 3 年等于 `r0 × 1.06²`；③ 商场扣点 `max(fixed_rent, revenue × pct_rent)` 在旺季高于保底时精确按抽点计提；④ 租期 24 个月而回本 28 个月 → `lease_coverage_ratio < 1.0` 且触发 `LEASE_SHORTER_THAN_PAYBACK(high)` 进入 🔴 `hard_kill`。 | `tests/unit/test_calc_lifecycle.py` |
| **P2-AC-3** | 纯标准库 NPV / IRR 数值准确性 | ① NPV 与逐月手工折现 $\sum CF_t / (1+r_m)^t$ 误差 **< 0.01 元**；② IRR 满足将其代回折现公式 $|\text{NPV}(\text{IRR})| < 10^{-4} \times I_0$；③ 现金流全负（无法回本）或无实根边界安全返回 `irr_annual=None`，不抛 `ValueError`/`ZeroDivisionError`；④ 未启用合同扩展时旧基线 `main.py` 与 P0/P1 数值偏差 **= 0**。 | `tests/unit/test_calc_lifecycle.py` |
| **P2-AC-4** | 30 类风险码全覆盖映射 | `classify_risk_tiers` 对全部 **30 类风险码**（P0 21 类 + P1 5 类 + P2 新增 4 类）100% 映射到 `hard_kill / negotiable / verify_required`，`unmapped == 0`。 | `tests/unit/test_report_decision_gate.py` + `tests/unit/test_report_p2_risks.py` |
| **P2-AC-5** | 投后实绩 SQLite 持久化与向后兼容 | ① `store_actuals` 表幂等建表，不破坏既有 `plans / versions / confirmations` 任何读写与迁移；② 同一 `(version_id, month)` 重复录入拒绝或受控更新并抛/记审计；③ 删除方案级联清理对应实绩，非法字段报中文 `RiaValidationError`。 | `tests/unit/test_plans_actuals.py` |
| **P2-AC-6** | 四维利润偏差归因闭合性与贝叶斯自校准 | ① `Δ客流 + Δ客单价 + Δ变动成本率 + Δ固定成本 (+ 结构交互项)` 严格等于 `实际月净利 - 预测月净利`，残差 **< 0.01 元**；② 经验贝叶斯收缩满足：单样本（$n=1$）偏移严格小于大样本（$n=12$）且受 `[0.60, 1.50]` 夹紧；③ `actual_to_reference_store()` 生成的 `ReferenceStore` 可直接传入 `estimate()` 走 `reference_store` 最高校准级；④ 未经用户确认不静默生效。 | `tests/unit/test_revenue_calibration_feedback.py` |
| **P2-AC-7** | 分层依赖静态校验 | `ria/plans/` 不 import `ria.revenue` / `ria.report` / `ria.calc`；`ria/ui/` 不直连 SQLite、不发网络请求、不含财务公式；`ria/contracts.py` 0 改动。 | `tests/acceptance/test_acceptance_p2_decision.py` |
| **P2-AC-8** | UI 与 Demo 端到端闭环 | ① `views_calc.py` 可勾选多候选点一键排序并展示帕累托图 + 可配置租约递增/免租期展示 NPV/IRR；② `views_history.py` 可录入月度实绩查看四维偏差归因并一键转参考店；③ `scripts/demo.py` 完整演示 P2 三大能力（离线退出码 0）。 | `tests/ui/test_app_p2.py` + `scripts/demo.py` |

### 6.2 合规、依赖与工程质量验收（P2-AC-9 ~ P2-AC-13）

| 编号 | 验收项 | 量化通过标准 | 验证命令 |
|---|---|---|---|
| **P2-AC-9** | 零新增第三方依赖 | `pyproject.toml` / `uv.lock` / `requirements.txt` 运行依赖清单不变（NPV/IRR/帕累托/归因/贝叶斯收缩纯标准库）；`test_item26_*` PASS。 | `uv run python -m pytest tests/acceptance/test_acceptance_docs.py -q` |
| **P2-AC-10** | 禁用词零命中与非决策替代 | 新增报告段落（多点位排序/合同生命周期/投后复盘）`FORBIDDEN_ABSOLUTE_WORDS` 命中数 **= 0**；不替用户拍板；固定保留「不构成投资建议」与 `SourceRef` 附录引用。 | `tests/acceptance/test_acceptance_p2_decision.py` |
| **P2-AC-11** | 全量测试与旧基线回归 | `python3 main.py` 旧基线数值 **0 偏差**；既有 **1,123 条测试全部通过**（0 xfailed），新增 P2 测试 **≥ 75 条**（总用例 ≥ 1,198）。 | `uv run python main.py && uv run python -m pytest -q` |
| **P2-AC-12** | 代码覆盖率 | 新增核心模块（`ria/calc/lifecycle.py`、`ria/report/ranking.py`、`ria/revenue/calibration_feedback.py`）覆盖率 **≥ 90%**；`ria/` 总覆盖率 **≥ 88%**。 | `uv run python -m pytest -q --cov=ria --cov-report=term-missing` |
| **P2-AC-13** | 一键离线冒烟与文档同步 | `bash scripts/smoke.sh` **6/6 PASS**；离线模式 0 外网调用、0 MCP 积分消耗；`docs/MODEL.md`、`docs/DEMO.md`、`docs/ARCHITECTURE.md`、`docs/ACCEPTANCE.md` 同步定稿。 | `bash scripts/smoke.sh` |

---

## 7. 实施前待确认的 3 个轻量设计选项

1. **租约与加盟合同生命周期模块默认开关**：建议默认关闭（仅当用户展开「租约与加盟合同生命周期」并启用或传入 `params.extras["lease_contract"]` / `["franchise_contract"]` 时触发），保证 P0/P1 旧测算与基线用例 0 偏差；同时在 UI 折叠面板预填行业常见默认参考（如 36 个月租期、1 个月免租、5% 年递增）方便一键体检。
2. **多候选点位批量排序的筛选上限与缓存复用**：建议单次批量筛选支持 2–10 个候选点（默认复用 `LocationStore` 缓存，mock 模式 0 耗时/0 积分；真实 MCP 模式严格受 `RIA_LOCATION_MAX_CALLS / MAX_CREDITS` 额度保护并在触发前提示预计积分消耗）。
3. **投后实绩自校准的默认生效门槛**：建议将「单店转 `ReferenceStore`」设为 1 个月稳态实绩即可手工一键转化（用户显式确认后使用）；将「同品类经验贝叶斯全局系数建议」设为积累 ≥ 3 条实绩记录后才展示建议按钮，避免 1–2 个月偶然波动误导后续选址。
