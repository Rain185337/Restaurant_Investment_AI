# P1 决策链路改造计划与验收指标

> 状态：**已实施并通过验收（2027-01-02，见 docs/ACCEPTANCE.md §10 与 docs/notes/P1.md）**  
> 日期：2027-01-02  
> 前置基线：P0 及复核整改已完成（`main@dee2f94` + P0 复核补丁；全量测试 1005 passed、覆盖率 88%、`scripts/smoke.sh` 6/6 PASS）  
> 适用范围：`ria/revenue/`、`ria/calc/`、`ria/report/`、`ria/ui/`、`config/`、`scripts/demo.py` 及对应测试与文档  
> 关联文档：`docs/plans/P0_DECISION_UPGRADE_PLAN.md`、`docs/notes/P0.md`、`docs/ARCHITECTURE.md`、`docs/MODEL.md`、`ria/contracts.py`

---

## 1. 改造背景与业务定位

P0 解决了「宏观/中观位置特征进入营收模型、竞争供需分母与三层决策门禁/逆向保本」的断点。在此基础上，面向预算 10–150 万元的餐饮加盟商，真实开店仍存在 **3 个决定生死的单店 UE（Unit Economics）与选址盲区**：

| 盲区 | 当前实现局限 | 对标行业标杆做法 |
|---|---|---|
| **1. 单渠道静态稳态假设** | `config/scenarios.yaml` 的 `delivery_share` 仅展示不参算；`ria/calc/engine.py` 把平台佣金乘以全额营收、包材费按固定月额计；`store_area` 不约束高峰出杯/翻台产能上限；累计回本不含淡旺季波动。 | 霸王茶姬将门店动线与产能上限纳入选址测算防爆单/防虚高；美团袋鼠参谋与头部茶饮按堂食（步行）+ 外卖（3km 骑行）双渠道拆分营收与履约成本；真实单店 UE 必查淡季叠加爬坡期的现金流谷底。 |
| **2. 确定性三点估算缺乏概率风险感** | 现有三情景仅改客流 ±20% 与食材率 ±2pp，敏感性为单因素局部扰动，无法回答「第一年亏钱的概率多大」「运气最差 10% 时回本要多久」「流动资金被击穿的概率是多少」。 | 成熟加盟投资模型使用蒙特卡洛联合抽样输出 P10/P50/P90 分位与首年亏损概率（>25% 触发高危红灯），揭示多因素并发下行的尾部风险。 |
| **3. 线上宏观数据与线下微观落位脱节** | 报告仅以文字提醒「去实地数人头、看物业」，数完后无回填与二次校准入口；云睿 MCP 500m–1km 宏观数据无法感知门头遮挡、阴阳面、无排烟道、电力增容、骑手禁入等致命死穴。 | 麦当劳/肯德基/瑞幸采用「线上初筛 → 线下踩点四步法（物业硬红线 + 视线锥体曝光 + 定点客流/竞品小票计数）→ 客流漏斗反哺模型校准」闭环。 |

---

## 2. 架构约束与兼容性底线

P1 改造严格延续项目工程与合规红线：

1. **零破坏冻结契约（`ria/contracts.py`）与旧 API 基线**：
   - 新增 P1 配置与计算结果优先落入既有 `extra` / `extras` / `meta` 字段（`CostParams.extras["channel_model" / "seasonality" / "field_audit"]`、`SiteSnapshot.extra["field_audit"]`、`RevenueEstimate.extra["channels" / "capacity" / "field_audit"]`、`CalcResult.extra` 或纯函数输出、`ReportData.meta["monte_carlo" / "field_audit" / "channel_summary"]`）；
   - `python3 main.py` 与 `tests/unit/test_calc_legacy.py` 旧基线数值 **0 偏差**；所有 P1 增强项在未启用（默认关闭或未填实地数据）时精确退化到 P0 行为，保证既有 1005 条测试全部通过。
2. **零新增第三方重依赖**：蒙特卡洛模拟与现金流时间轴使用 Python 标准库（`random.Random(seed)` / `math`），不引入 `numpy` / `scipy`，保证 `uv.lock` 与 `requirements.txt` 稳定、纯标准库内核可执行、单次 2,000 次模拟耗时 **< 100ms** 且固定种子 100% 可复现。
3. **口径透明与禁用词零命中**：所有概率分布、产能假设、季节系数、实地转化率区间均配置在 YAML，附带 `SourceRef` 并在报告附录生成 `[S#]` 引用；禁止出现 `FORBIDDEN_ABSOLUTE_WORDS`（0 命中），固定保留「不构成投资建议」与「模拟概率基于输入假设，不代表真实发生概率」。
4. **离线优先与零额外默认积分**：双渠道优先复用快照已有的 `reach.bike`（`mall.json` / `community.json` 均已自带骑行可达圈；真实模式仅在 `RIA_LOCATION_REACH_MODES` 包含 `bike` 时查询，不强制增加 MCP 调用）。

---

## 3. 分模块详细改造方案

### 3.1 P1-1：「堂食 + 外卖」双渠道模型 + 面积产能封顶 + 淡旺季现金流

#### 设计要点

1. **品类渠道、产能与季节性配置扩展（`config/category_profiles.yaml`）**
   为 7 类品类（`milk_tea / coffee / fast_food / hotpot / breakfast / bakery / generic`）补充 3 段可编辑示例假设：
   - **`channel_defaults`**：
     - `default_delivery_share`（按店型细分，如奶茶商场 `0.25` / 社区 `0.40`，火锅 `0.15`，快餐 `0.35`）；
     - `delivery_aov_multiplier`（外卖客单价相对堂食系数，默认如 `1.05`~`1.15` 含满减凑单口径）；
     - `delivery_commission_rate_default`（外卖平台有效扣点参考，如 `0.18`~`0.22`，仅作用于外卖营收）；
     - `packaging_cost_per_order`（单均外卖包材费，如茶饮 `1.2` 元/单、快餐 `2.0` 元/单、火锅 `5.0` 元/单）；
     - `bike_area_reference_km2`（骑行 10 分钟参考可达面积，默认 `5.0` km²）。
   - **`capacity`（产能上限参数）**：
     - `max_orders_per_sqm_day`（每㎡日最大接待/出杯上限，如奶茶 `14.0`、咖啡 `10.0`、快餐 `8.0`、早餐 `10.0`、烘焙 `7.0`、火锅 `1.8`）；
     - `max_orders_per_employee_day`（单人日产能上限，如茶饮 `120`、咖啡 `100`、快餐 `90`、火锅 `25`）；
     - 门店日产能上限：$Q_{\max} = \min(\text{area} \times c_{\text{sqm}},\ \text{employees} \times c_{\text{emp}})$（面积或员工为 0 时仅取有效项）。
   - **`seasonality_curve`（12 个月季节系数，强制校验均值 = 1.0）**：
     - 如 `milk_tea`：`[0.72, 0.78, 0.90, 1.02, 1.15, 1.24, 1.28, 1.25, 1.08, 0.96, 0.84, 0.78]`；
     - `hotpot`：`[1.26, 1.20, 1.02, 0.88, 0.80, 0.74, 0.72, 0.76, 0.92, 1.08, 1.20, 1.22]`；
     - `fast_food` / `breakfast`：相对平稳（`0.92 ~ 1.06`）。

2. **双渠道营收拆分与产能守卫（新增 `ria/revenue/channels.py`，集成于 `ria/revenue/model.py`）**
   - 触发方式：在 `params.extras["channel_model"]` 中设 `enabled=True`（可覆盖 `delivery_share`、`delivery_aov_multiplier`、`cap_at_capacity` 等）；未开启时 `estimate()` 输出与 P0 完全一致，但仍在 `extra["capacity"]` 给出只读产能健康度诊断。
   - 拆分口径：
     - 外卖可达修正：读取 `snapshot_reach_area_km2(snapshot, mode="bike", minutes=10)`，按 `clamp((bike_area / ref_bike_area) ** 0.20, 0.85, 1.15)` 调节外卖订单需求（缺失骑行可达圈时为 `1.0` + 警告）；
     - 总日单量拆为 `dine_in_orders`（堂食）与 `delivery_orders`（外卖），外卖营收按 `delivery_orders × (AOV × delivery_aov_multiplier) × days` 单独汇总；
     - **产能守卫**：当 `daily_customers.base > Q_max` 或 `daily_customers.high > Q_max` 时，在 `extra["capacity"]` 记录超载比例 `utilization_ratio = base / Q_max`；
       - 超过 100% 触发新风险 **`CAPACITY_EXCEEDED`**（`base > Q_max` 为 `high`，仅 `high > Q_max` 为 `medium`）；
       - 若开启 `cap_at_capacity=True`，将对应档位日客流截断至 `Q_max` 并在 `warnings` 与 `assumptions` 注明「受门店面积/人力产能上限封顶」。

3. **精准双渠道成本联动与淡旺季现金流时间轴（`ria/calc/engine.py` + 新增 `ria/calc/cashflow.py`）**
   - **双渠道成本联动（`channel_model.enabled=True` 时生效，旧路径 0 变化）**：
     - 平台抽佣仅作用于外卖营收：`platform_commission = delivery_revenue × delivery_commission_rate`（替代把抽佣乘在全额营收上的粗口径）；
     - 包材耗材 = 固定 `monthly_packaging` + `monthly_delivery_orders × packaging_cost_per_order`；
     - 等效综合变动成本率按 `total_variable_cost / total_revenue` 汇总，保证与保本、逆向保本口径 100% 自洽。
   - **淡旺季 + 爬坡期逐月现金流模拟（`ria/calc/cashflow.py::simulate_cashflow_timeline`）**：
     - 输入：`CalcResult` / `CostParams`、12 个月季节系数 `seasonality_curve`、`opening_month ∈ 1..12`、模拟月数（默认 36 个月，回本上限 600 月）；
     - 第 $m$ 个经营月对应的自然月 $cal\_month = ((opening\_month - 1 + m - 1) \bmod 12) + 1$，当月营收系数 $= \text{ramp}_m \times \text{season}_{cal\_month}$；
     - 输出：
       - `monthly_series`（逐月营收、净现金流、累计现金流、累计经营现金流）；
       - `seasonal_payback_month`（含爬坡 + 淡旺季的累计回本月份）；
       - `peak_operating_deficit`（开业后经营现金流最大累计负缺口，即「除初始投入外，最惨月份账上额外要贴多少钱」）；
       - `trough_month`（现金流谷底发生在开业第几月 / 对应几月）；
       - `working_capital_breached`（`peak_operating_deficit > working_capital` → 触发风险 **`SEASONAL_CASH_CRUNCH`**）。

#### 涉及文件
- 修改：`config/category_profiles.yaml`、`ria/revenue/model.py`、`ria/calc/engine.py`、`ria/calc/__init__.py`、`ria/report/risks.py`、`config/profile_rules.yaml`；
- 新增：`ria/revenue/channels.py`、`ria/calc/cashflow.py`。

---

### 3.2 P1-2：轻量蒙特卡洛概率模拟（纯标准库，确定性可复现）

#### 设计要点

1. **新增模块 `ria/calc/montecarlo.py::run_monte_carlo(...)`**
   - **纯标准库确定性实现**：使用 `random.Random(seed)`（默认 `seed=20270102`、`n_trials=2000`，允许配置 `500 ~ 10000`），同输入 100% 复现完全一致的结果。
   - **联合抽样变量与相关性设计**：

   | 随机变量 | 抽样分布 | 来源 / 默认范围 | 相关性耦合 |
   |---|---|---|---|
   | 日客流 $Q$ | `triangular(low, high, mode=base)` | `RevenueEstimate.daily_customers`（无则基准 × `[0.75, 1.0, 1.25]`） | 驱动变量 |
   | 客单价 $P$ | `triangular(low, high, mode=base)` | `RevenueEstimate.average_order_value`（无则基准 × `[0.90, 1.0, 1.10]`） | 独立 |
   | 食材成本率 $c_{\text{mat}}$ | `triangular(base - 0.03, base + 0.04, mode=base)` | `CostParams.material_cost_ratio`（截断 `[0.05, 0.90]`） | 与客流负向微耦合（低客流期损耗率微升 +0.01~0.02） |
   | 初始投入超支系数 $\kappa$ | `triangular(1.00, 1.18, mode=1.05)`（可关闭为 1.0） | 贴合餐饮装修/设备普遍超支现实（配置化） | 独立 |
   | 外卖占比（双渠道启用时） | `triangular(low, high, mode=base)` | `channel_model` 区间 | 独立 |

   - **单次试验计算**：复用与 `ria/calc/engine.py` 完全一致的 P&L、固定成本、折旧、爬坡（及可选淡旺季）口径，避免两套公式漂移。
   - **输出指标结构**（JSON 可序列化，写入 `ReportData.meta["monte_carlo"]`）：
     - `n_trials`、`seed`、`assumptions`（带 `SourceRef`）；
     - 稳态月净利分位：`profit_p10`、`profit_p50`、`profit_p90`、`monthly_loss_prob`；
     - 首年（12 个月含爬坡/可选淡旺季）指标：`first_year_profit_p10/p50/p90`、**`first_year_loss_prob`**（首年累计经营亏损概率）；
     - 回本周期分位（仅可回本样本 + 总体有效分位）：`payback_p50`、`payback_p90`（超 600 月或负利润计为不可回本）、**`unrecoverable_prob`**、`payback_within_threshold_prob`（在用户画像回本阈值 $T$ 内回本的概率）；
     - 现金流安全垫指标：**`cash_crunch_prob`**（首年最大经营现金缺口超过 `working_capital` 的概率）；
     - 直方图分箱数据 `histogram`（供 UI Plotly 渲染回本/净利概率分布图，UI 不写统计计算）。

2. **风险规则与报告集成**
   - 在 `config/profile_rules.yaml` 新增 `monte_carlo` 配置段及 2 类新风险码：
     - **`HIGH_LOSS_PROBABILITY`**：`first_year_loss_prob ≥ 0.25` 触发 `medium`（入 `negotiable`），`≥ 0.40` 触发 `high`（入 🔴 `hard_kill`）；
     - **`CASH_CRUNCH_PROB_HIGH`**：`cash_crunch_prob ≥ 0.30` 触发 `medium`（≥ 0.50 升级 `high`）。
   - 在报告「三情景」后或「回本与保本」下追加「概率压力测试（蒙特卡洛 2,000 次模拟）」表，固定注明：「模拟概率基于所设分布假设，不是真实发生概率，不构成投资建议」。

#### 涉及文件
- 新增：`ria/calc/montecarlo.py`；
- 修改：`ria/calc/__init__.py`、`config/profile_rules.yaml`、`ria/report/risks.py`、`ria/report/builder.py`、`ria/ui/charts.py`、`ria/ui/views_calc.py`、`ria/ui/views_report.py`。

---

### 3.3 P1-3：线下实地踩点回填与微观校准闭环（Micro-location Field Audit）

#### 设计要点

1. **新增配置文件 `config/field_audit_rules.yaml`**
   结构化定义 3 组可配置规则（零硬编码）：
   - **物业硬件一票否决项（`property_checks`）**：
     - `fire_safety`（正规消防/产权清晰，全品类必检）；
     - `exhaust_and_env`（独立排烟与环保合规，重油烟品类如快餐/火锅必检，茶饮/咖啡可选）；
     - `power_capacity`（电力负荷 kW 达标或增容可控，全品类必检）；
     - `water_drainage`（上下水/排污达标，全品类必检）；
     - `rider_access`（骑手临停与取餐动线通畅，外卖占比 ≥ 30% 时标为关键风险，否则提示）。
   - **微观曝光与动线评分（`micro_exposure`）**：
     - 4 项 1–5 分制可观测指标：`visibility_cone`（20m/10m/5m 视线无遮挡，权重 0.35）、`main_flow_side`（人流主动线顺路侧，权重 0.30）、`storefront_width_access`（面宽/无阶梯障碍，权重 0.20）、`sun_shade_side`（阳面/舒适侧，权重 0.15）；
     - 加权均分 $s \in [1, 5]$ 线性映射至微观曝光修正系数 `micro_exposure_factor ∈ [0.75, 1.15]`（3.0 分对应 1.00；未填返回 `1.00`）。
   - **品类客流漏斗转化参数（`funnel_rates`）**：
     - 为 7 类品类提供可编辑的默认漏斗区间（示例假设，带 `SourceRef.benchmark`）：
       - `visibility_capture_rate`（昭示捕捉率，如奶茶 `0.06 / 0.10 / 0.14`、快餐 `0.08 / 0.12 / 0.16`）；
       - `entry_conversion_rate`（进店/下单转化率，如奶茶 `0.12 / 0.18 / 0.25`、咖啡 `0.10 / 0.15 / 0.22`）。

2. **新增纯函数模块 `ria/revenue/field_audit.py`**
   - `normalize_field_audit(raw) -> dict`：校验并规范化实地踩点表单（支持传入 `snapshot.extra["field_audit"]` 或 `params.extras["field_audit"]`）。
   - **两种实地校准计算路径**：
     1. **过路客流漏斗法（`mode="footfall_funnel"`）**：
        - 输入：工作日/周末有效过路客流（可直接填日均有效过路人数，或填早/午/晚高峰实测人/小时 + 有效营业小时折算系数）；
        - 公式：
          $$Q_{\text{field}} = \text{日均有效过路客流} \times (\text{昭示捕捉率} \times \text{micro\_exposure\_factor}) \times \text{进店转化率}$$
     2. **同商圈竞品对标法（`mode="competitor_ticket"`）**：
        - 输入：隔壁同品类成熟门店实测日单量（如小票号/出杯计数）+ 相对位置/面积折算系数（默认 `0.70 / 0.85 / 1.00`，避免新手直接照抄老店峰值）；
        - 公式：$Q_{\text{field}} = Q_{\text{peer\_store}} \times \text{折算系数} \times \text{micro\_exposure\_factor}$。
   - **接入 `ria/revenue/model.py` 6 级校准优先级阶梯**：
     `reference_store` > **`field_audit`（实地计数校准）** > `category_benchmark` > `peer_relative` > `district_relative` > `uncalibrated`。
     - 走 `field_audit` 路径时：不再触发 `LOCATION_UNCALIBRATED`，日客流区间来源标注为 `SourceRef.user("实地踩点实测数据")` + 漏斗转化率 `SourceRef.benchmark(...)`；若同时存在未通过的物业硬件硬伤，由 `ria/report/risks.py` 触发 **`PROPERTY_COMPLIANCE_BLOCK`（`high` → 🔴 `hard_kill` 红线拦截）**。
     - 即使只填了物业/微观曝光而未填客流计数，仍独立输出微观曝光系数（可选温和修正）与物业红线拦截！

3. **UI 与版本对比闭环**
   - 在 `ria/ui/views_location.py` 新增可折叠区块「实地踩点回填（可选：物业红线 / 微观曝光 / 实测客流）」；
   - 保存到会话并随 `PlanService.save_version` 落入 SQLite 版本快照，用户可直观对比「v1 线上初筛（uncalibrated/peer_relative）」vs「v2 实地踩点校准（field_audit）」。

#### 涉及文件
- 新增：`config/field_audit_rules.yaml`、`ria/revenue/field_audit.py`；
- 修改：`ria/revenue/model.py`、`ria/report/risks.py`、`config/profile_rules.yaml`、`ria/report/builder.py`、`ria/ui/flows.py`、`ria/ui/views_location.py`、`ria/ui/views_calc.py`、`ria/ui/views_report.py`、`scripts/demo.py`。

---

## 4. 风险码与门禁映射增量（P1 新增 5 类 → 共 26 类）

| 新增风险码 | 默认严重级 | 门禁归属 | 触发条件 |
|---|---|---|---|
| `PROPERTY_COMPLIANCE_BLOCK` | `high` | 🔴 `hard_kill` | 实地踩点存在不可整改的物业/消防/排烟/电力/上下水硬伤 |
| `CAPACITY_EXCEEDED` | `high`（仅 high 档超载为 `medium`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 预估日客流超过面积/人力产能上限 $Q_{\max}$ |
| `SEASONAL_CASH_CRUNCH` | `high`（或 `medium`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 淡旺季 + 爬坡期最大累计经营现金缺口超过流动资金 |
| `HIGH_LOSS_PROBABILITY` | `medium`（≥ 40% → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 蒙特卡洛首年亏损概率 ≥ 25%（配置化阈值） |
| `CASH_CRUNCH_PROB_HIGH` | `medium`（≥ 50% → `high`） | `high` → 🔴 `hard_kill`；`medium` → 🟡 `negotiable` | 蒙特卡洛首年流动资金击穿概率 ≥ 30% |

---

## 5. 实施波次与排期

| 波次 | 范围 | 核心交付物 | 前置依赖 | 阶段自检 |
|---|---|---|---|---|
| **Wave A** | P1-1 双渠道 + 产能上限 + 淡旺季现金流 | `config/category_profiles.yaml`、`ria/revenue/channels.py`、`ria/revenue/model.py`、`ria/calc/cashflow.py`、`ria/calc/engine.py`、对应单测 | 无 | `pytest tests/unit/test_revenue_*.py tests/unit/test_calc_*.py` 全绿 |
| **Wave B** | P1-2 蒙特卡洛模拟 + P1-3 实地踩点闭环 | `ria/calc/montecarlo.py`、`config/field_audit_rules.yaml`、`ria/revenue/field_audit.py`、`ria/report/risks.py`、`ria/report/builder.py`、`config/profile_rules.yaml`、对应单测 | Wave A | `pytest tests/unit/test_calc_*.py tests/unit/test_revenue_*.py tests/unit/test_report_*.py` 全绿 |
| **Wave C** | UI 透出（踩点回填卡/双渠道开关/概率分布图）+ Demo 联动 + 文档定稿 + 全量验收 | `ria/ui/charts.py`、`flows.py`、`views_location.py`、`views_calc.py`、`views_report.py`、`scripts/demo.py`、`docs/MODEL.md`、`docs/DEMO.md`、`tests/ui/`、`tests/acceptance/` | Wave B | 全量 `pytest` + 覆盖率 + `bash scripts/smoke.sh` 6/6 PASS |

---

## 6. P1 量化验收指标（Acceptance Criteria）

### 6.1 业务模型与决策准确性验收（P1-AC-1 ~ P1-AC-8）

| 编号 | 验收项 | 量化通过标准 | 验证载体 |
|---|---|---|---|
| **P1-AC-1** | 双渠道成本精准联动 | 开启 `channel_model`（外卖占比 40%、外卖佣金 20%、包材 1.5 元/单）时：① 平台佣金精确等于 `delivery_revenue × 0.20`（**不乘堂食营收**）；② 包材成本精确等于 `monthly_packaging + delivery_orders × 1.5`；③ 未开启时与 P0/旧基线数值偏差 **= 0**。 | `tests/unit/test_revenue_channels.py` + `tests/unit/test_calc_channel_ue.py` |
| **P1-AC-2** | 骑行可达圈驱动外卖与产能封顶 | ① 骑行 10 分钟可达面积越大，外卖可达修正单调不减；② 30㎡ 奶茶店在超高客流（如 600 人/日 > $Q_{\max}$）下触发 `CAPACITY_EXCEEDED`，开启 `cap_at_capacity=True` 后日客流被严格封顶在 $Q_{\max}$ 且写入假设/警告。 | `tests/unit/test_revenue_channels.py` |
| **P1-AC-3** | 淡旺季系数均值守恒与开业月敏感性 | ① `config/category_profiles.yaml` 全部品类 12 个月季节系数算术均值与 `1.0` 误差 **< 1e-4**；② 奶茶店冬季（11 月）开业叠加 3 个月爬坡的 `peak_operating_deficit` 严格大于春末（4 月）开业；③ 缺口大于 `working_capital` 时触发 `SEASONAL_CASH_CRUNCH`。 | `tests/unit/test_calc_cashflow.py` |
| **P1-AC-4** | 蒙特卡洛确定性、性能与单调性 | ① 同输入同 `seed` 两次 `run_monte_carlo(n_trials=2000)` 结果**逐位一致**；② 单次 2,000 次模拟耗时 **< 150ms**（目标 < 80ms）；③ 满足分位单调性 `p10 ≤ p50 ≤ p90` 且 `0 ≤ prob ≤ 1`；④ 降低租金或提高客流后 `first_year_loss_prob` 单调不升；⑤ 首年亏损概率 ≥ 25% / ≥ 40% 分别触发 `HIGH_LOSS_PROBABILITY`（`medium` / `high`）。 | `tests/unit/test_calc_montecarlo.py` |
| **P1-AC-5** | 实地踩点一票否决红线 | 物业检查任一核心必检项（如消防或重餐饮排烟）标记为 `False`（不可整改）→ 立即触发 `PROPERTY_COMPLIANCE_BLOCK(high)`，三层门禁强制置为 `red_blocked`（🔴 红线拦截），且不因租金低或营收高而绕过。 | `tests/unit/test_revenue_field_audit.py` + `tests/unit/test_report_decision_gate.py` |
| **P1-AC-6** | 实地客流漏斗与竞品小票校准 | ① 填入过路有效客流 + 微观曝光评分 → `calibration == "field_audit"`、不再触发 `LOCATION_UNCALIBRATED`、日客流区间符合漏斗公式误差 **< 0.5 人/日**；② 优先级严格满足 `reference_store > field_audit > category_benchmark > peer_relative > uncalibrated`；③ 实地数据来源明确标注 `kind="user"`。 | `tests/unit/test_revenue_field_audit.py` |
| **P1-AC-7** | 26 类风险码全覆盖映射 | `classify_risk_tiers` 对全部 **26 类风险码**（P0 21 类 + P1 新增 5 类）100% 映射到 `hard_kill / negotiable / verify_required`，`unmapped == 0`。 | `tests/unit/test_report_decision_gate.py` |
| **P1-AC-8** | UI 与 Demo 端到端闭环 | ① `views_location.py` 实地踩点表单可录入并流转至测算与报告；② `views_calc.py` 可切换双渠道/季节性并展示蒙特卡洛概率分布图与关键分位；③ `scripts/demo.py` 展示「线上初筛 vs 实地踩点校准」版本对比及概率压力指标。 | `tests/ui/test_app_p1.py` + `scripts/demo.py` |

### 6.2 合规、依赖与工程质量验收（P1-AC-9 ~ P1-AC-13）

| 编号 | 验收项 | 量化通过标准 | 验证命令 |
|---|---|---|---|
| **P1-AC-9** | 零新增第三方依赖 | `pyproject.toml` / `requirements.txt` 运行依赖清单不变（纯标准库实现蒙特卡洛与时间轴）；`test_item26_*` PASS。 | `uv run python -m pytest tests/acceptance/test_acceptance_docs.py -q` |
| **P1-AC-10** | 禁用词零命中与概率口径透明 | 新增报告段落（双渠道/淡旺季/蒙特卡洛/实地踩点）禁用词命中数 **= 0**；保留「不构成投资建议」与「模拟概率基于输入假设」说明；所有新增系数与阈值均来自 YAML 配置并挂 `SourceRef`。 | `tests/acceptance/test_acceptance_p1_decision.py` |
| **P1-AC-11** | 全量测试与旧基线回归 | `python3 main.py` 旧基线数值 **0 偏差**；原有 **1005 条测试全部通过**（0 xfailed），新增 P1 测试 **≥ 75 条**（总用例 ≥ 1080）。 | `uv run python main.py && uv run python -m pytest -q` |
| **P1-AC-12** | 代码覆盖率 | 新增核心模块（`ria/revenue/channels.py`、`ria/revenue/field_audit.py`、`ria/calc/cashflow.py`、`ria/calc/montecarlo.py`）覆盖率 **≥ 90%**；`ria/` 总覆盖率 **≥ 88%**。 | `uv run python -m pytest -q --cov=ria --cov-report=term-missing` |
| **P1-AC-13** | 一键离线冒烟与文档同步 | `bash scripts/smoke.sh` **6/6 PASS**；离线模式 0 外网调用、0 MCP 积分消耗；`docs/MODEL.md`、`docs/DEMO.md`、`docs/ARCHITECTURE.md` 同步定稿。 | `bash scripts/smoke.sh` |

---

## 7. 实施前待确认的 3 个轻量设计选项

1. **蒙特卡洛默认触发方式**：建议在报告生成与测算页默认开启（2,000 次耗时 < 80ms，确定性种子，零外网依赖），并提供配置开关 `enable_monte_carlo` 可按需关闭。
2. **产能上限默认行为**：建议默认开启「产能诊断 + `CAPACITY_EXCEEDED` 风险预警」，但是否自动截断营收（`cap_at_capacity`）设为可选勾选（默认 `False` 诊断提示，勾选 `True` 封顶），避免让用户困惑为什么客流突然被锁死。
3. **双渠道默认行为**：建议在套用 `mall / community` 场景模板时仅预填参考外卖占比与包材单价，默认保持 `channel_model.enabled = False`（不改变 P0 演示数字），在 UI 测算页和 `demo.py` 提供一键开启演示双渠道差异。
