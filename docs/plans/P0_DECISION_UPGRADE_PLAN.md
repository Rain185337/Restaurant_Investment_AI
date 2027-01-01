# P0 决策链路改造计划与验收指标

> 状态：**已实施并通过验收（2027-01-02，见 docs/ACCEPTANCE.md §9 与 docs/notes/P0.md）**  
> 日期：2027-01-02  
> 适用范围：`ria/revenue/`、`ria/location/`、`ria/report/`、`ria/ui/`、`config/`、`scripts/demo.py` 及对应测试与文档  
> 基线版本：`main@23ed5f3`（全量测试 911 passed、覆盖率 87%、`scripts/smoke.sh` 6/6 PASS）  
> 关联文档：`docs/ARCHITECTURE.md`、`docs/MODEL.md`、`docs/DEMO.md`、`docs/ACCEPTANCE.md`、`ria/contracts.py`

---

## 1. 改造背景与核心问题

当前项目已完成「对话采集 → 位置取数 → 营收假设 → 确定性财务测算 → 画像规则/风险/建议 → 方案版本与报告」的工程闭环，但从**真实餐饮开店决策有效性**审视（对标高德云图五维避坑模型、美团袋鼠参谋、头部连锁选址与单店 UE 体系），核心决策链路存在 4 个高影响断点：

| 断点 | 当前源码位置 | 业务表现与缺陷 |
|---|---|---|
| **1. 客流指数默认被架空** | `ria/revenue/model.py::_compute_daily_customers` | 无参考店/显式锚点时固定走 `uncalibrated`（`relative_heat = 1.0`），客流指数完全不进入日客流计算；在 `docs/DEMO.md` 对比中，客流指数高 11 倍的春熙路商场店预估日客流（96 人/日）反低于建设路社区店（100 人/日）。 |
| **2. 已采集位置特征大量沉睡** | `ria/revenue/model.py::_consumption_tilt`、`ria/location/fixtures/*.json` | `dining_consumption_level` 真实返回为价格区间桶（`0-49`、`50-99`…），`_consumption_tilt` 只认 `high/low` 导致失效回落；`age_distribution`、`dining_preference`、`tgi`、`visitor_profile`、`hourly_traffic` 未参与品类客群匹配与时段错配校验。 |
| **3. 竞争模型单一负面惩罚** | `ria/revenue/model.py::_compute_competition` | 只按绝对密度单调扣分（下限 0.70），未结合区域客流计算「店均客流分母」，把高客流核心商圈误判成纯内卷；也未识别 `competition.items` 中的同品牌近距蚕食。 |
| **4. 风险缺分层、缺逆向底线与招商核验** | `ria/report/risks.py`、`ria/report/advice.py` | 16 类风险未区分「一票否决红线」与「可谈判优化项」；缺少加盟商最关心的逆向解析解（目标回本下的最高可承受租金、低谷期现金存活月数）以及品牌方招商宣称口径的客观核验工具。 |

---

## 2. 架构约束与兼容性底线

P0 改造严格遵守以下 5 条不可妥协的工程与合规底线：

1. **零破坏冻结契约（`ria/contracts.py`）**：新增结构化数据优先落入已有契约的 `extra` / `extras` / `meta` 字段（`RevenueEstimate.extra`、`CostParams.extras`、`SiteSnapshot.extra`、`ReportData.meta`），不删除或重命名任何既有字段，保证历史 SQLite 方案库 JSON 反序列化 100% 向后兼容。
2. **保护单点防呆底线（D1 回归不变）**：对**单点**调用 `estimate(snap, profile, params)` 且无参考店、无显式锚点、无对照点集合、无行政区基准时，**仍必须返回 `calibration="uncalibrated"`、`relative_heat.base == 1.0` 与未校准警告**，防止跨尺度指数膨胀。
3. **确定性计算与全配置化**：所有公式与逆向求解均为纯 Python 确定性逻辑（LLM 不参与算钱）；所有新增系数、品类客群画像、风险阈值与红线映射均写入 YAML 配置或配置字典，代码零硬编码阈值。
4. **口径与合规红线**：严格坚持「指数 ≠ 人数、月均 ≠ 实时、不构成投资建议」；所有新增报告文案、门禁汇总、逆向建议与招商核验文本均经过 `soften_absolute_wording` 校验，禁用词（`FORBIDDEN_ABSOLUTE_WORDS`）命中数为 **0**；每条新增假设绑定 `SourceRef`。
5. **离线优先与零额外默认额度消耗**：默认 `LOCATION_PROVIDER=mock` 不访问网络、0 MCP 积分消耗；真实模式下行政区基准查询受缓存与独立开关保护（不静默放大积分消耗）。

---

## 3. 分模块详细改造方案

### 3.1 P0-1：客流相对校准体系升级

#### 设计要点

1. **围栏面积密度归一化（解决跨半径失真）**
   - `mall.json` 半径 1000m（面积 $\approx 3.1416\text{ km}^2$）、`community.json` 半径 500m（面积 $\approx 0.7854\text{ km}^2$），直接比原始指数会引入 4 倍几何面积偏差。
   - 在 `ria/revenue/model.py` 新增 `_compute_scope_area_km2(snapshot)` 与密度换算：
     $$\text{site\_index\_density} = \frac{\text{site\_index}}{\text{scope\_area\_km2}}$$
     - 圆形围栏（`radius_m` 或 `CIRCLE(...)` WKT）：$\pi (r/1000)^2$；
     - 多边形 WKT：基于经纬度等距投影近似求面积；
     - 纯 AOI 且无面积元数据：退回原始 `site_index` 并在 `warnings` 注明「统计范围面积缺失，按原始指数比较，口径可能存在尺度差异」。
   - 以现有 mock 夹具为例：春熙路 $283.2\text{k}/\text{km}^2$ vs 建设路 $102.7\text{k}/\text{km}^2$，密度比约 **2.76×**（消除 4× 面积偏差）。

2. **5 级校准优先级阶梯**
   由高到低：
   1. `reference_store`（同品牌/同品类参考店校准——最高精度）；
   2. `category_benchmark`（用户/上层显式锚点或显式 opt-in 配置锚点）；
   3. **`peer_relative`（新增：多候选点同口径相对校准）**：
      - 新增批量入口 `ria.revenue.estimate_batch(snapshots, profile, params=None, reference_store=None) -> list[RevenueEstimate]`，同时支持通过 `params.extras["revenue_model"]["peer_index_densities"]` 传入对照密度集合；
      - 仅当存在 ≥2 个有效对照点且同 `month` 时生效；取对照集合密度的**几何均值** $D_{\text{peer}}$ 作为基准锚点，使用保守弹性 $\beta_{\text{peer}} = 0.45$（夹紧区间 `[0.55, 1.85]`，不确定性带宽 ±18%）：
        $$\text{relative\_heat} = \text{clamp}\left(\frac{D_{\text{site}}}{D_{\text{peer}}},\ 0.25,\ 4.0\right)^{0.45}$$
      - `capture_rate = None`，附带半校准 warning：「当前为多候选点相对热度校准（未绑定真实参考店），适用于点位横向对比排序，单点绝对客流仍需参考店或实地计数核实」。
   4. **`district_relative`（新增：同行政区/同城基准校准）**：
      - 当 `snapshot.extra["district_baseline"]`（含 `index_density` 或同口径 `index`、统计月份、来源 `SourceRef`）存在且为正时，使用保守弹性 $\beta_{\text{district}} = 0.45$ 计算相对热度并标注 `calibration="district_relative"` + 半校准 warning；
      - 位置层复用 `ria/location/tool_registry.json` 已登记的 `amap_gapi_month_adcode_flow_insight`（真实模式受环境变量 `RIA_LOCATION_DISTRICT_BASELINE=1` 控制，默认关闭以免增加积分；mock 夹具中补充示例 `district_baseline` 仅在显式开启或提供时生效，确保单点默认回归不变）。
   5. `uncalibrated`（默认单点兜底：`relative_heat = 1.0` + 完整未校准警告）。

#### 涉及文件
- `ria/revenue/model.py`：面积密度计算、`peer_relative` / `district_relative` 分支、`estimate_batch()`；
- `ria/revenue/__init__.py`：导出 `estimate_batch`；
- `ria/revenue/benchmarks.py`：新增 `peer_heat_elasticity`、`peer_heat_ratio_min/max`、`peer_heat_min/max`、`peer_heat_uncertainty`、`district_heat_elasticity` 等可覆盖默认系数；
- `ria/location/provider.py`：封装可选的行政区基准查询方法 `district_traffic_baseline(adcode, month)`（走现有缓存与额度控制）；
- `ria/ui/flows.py` & `scripts/demo.py`：多点位对比路径支持 `estimate_batch`（并在界面与演示中明确标注校准级别）。

---

### 3.2 P0-2：沉睡位置特征激活（价格带 + 客群 TGI + 时段对齐）

#### 设计要点

1. **餐饮消费价格区间桶解析（修复 `dining_consumption_level` 失效）**
   - 在 `_consumption_tilt(snapshot)` 中保持双分支：
     - **分支 1（兼容既有逻辑）**：存在 `high / 高 / low / 低` 标签时，完全沿用原 `(high - low) / total` 公式；
     - **分支 2（新增价格区间桶解析）**：解析形如 `0-49`、`50-99`、`100-199`、`500-`、`≤30`、`≥200` 的区间桶，计算：
       - 桶中值 $m_i$（开放上限桶 `[a, ∞)` 取 $1.25a$，开放下限桶 `[0, b]` 取 $0.5b$）；
       - **商圈餐饮加权期望客单价** $E_{\text{spend}} = \sum p_i m_i$；
       - **低/中高消费段占比倾斜度**：按配置分界点（默认低消费 ≤50 元、高消费 ≥100 元，可按品类覆盖）计算等效 `tilt ∈ [-1, 1]`，接入现有客单价修正（保持上限 ±18%）；
       - **价格带错配诊断**：当门店客单价锚点中值 > 商圈 80% 消费累积上限，或 `aov_anchor > E_spend × 1.6`（可配置）时，在 `RevenueEstimate.extra["price_tier_fit"]` 记录错配证据，由 `ria/report/risks.py` 触发 **`PRICE_TIER_MISMATCH`**。

2. **客群-品类匹配度（Audience & TGI Fit）**
   - 新建配置文件 **`config/category_profiles.yaml`**（结构化配置，无代码硬编码），覆盖 `milk_tea / coffee / fast_food / hotpot / breakfast / bakery / generic`：
     ```yaml
     version: 1
     categories:
       milk_tea:
         label: "奶茶/茶饮"
         target_age_buckets: ["19-24", "25-29", "30-34"]
         target_age_benchmark_share: 0.40       # 城市参考目标年龄占比
         preference_keys: ["奶茶/茶饮", "奶茶", "茶饮", "饮品"]
         preference_benchmark_share: 0.12
         primary_hours: [11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21]
         crowd_bias: "visit_or_balanced"        # home / visit / visit_or_balanced
       coffee:
         label: "咖啡"
         target_age_buckets: ["25-29", "30-34", "35-39"]
         target_age_benchmark_share: 0.42
         preference_keys: ["咖啡"]
         preference_benchmark_share: 0.10
         primary_hours: [8, 9, 10, 11, 12, 13, 14, 15, 16]
         crowd_bias: "visit_or_balanced"
       breakfast:
         label: "早餐"
         target_age_buckets: ["25-29", "30-34", "35-39", "40-44", "45-49", "50-54"]
         target_age_benchmark_share: 0.65
         preference_keys: ["早餐", "快餐"]
         preference_benchmark_share: 0.12
         primary_hours: [6, 7, 8, 9, 10]
         crowd_bias: "home"
       # ... fast_food / hotpot / bakery / generic
     ```
   - 新建纯函数模块 **`ria/revenue/fit.py`**：
     - `evaluate_audience_fit(snapshot, category_key, profile_cfg)`：综合目标年龄占比得分（权重 0.45）、`dining_preference` 命中占比得分（权重 0.35）、命中目标年龄段 `tgi` 得分（权重 0.20）；缺失子维度自动重归一化权重，全部缺失时返回 `score=None, factor=1.0`；
     - 输出 `audience_fit_score ∈ [0, 1]` 与建议温和系数 `factor ∈ [0.90, 1.10]`（默认写入 `RevenueEstimate.extra["audience_fit"]`，并通过配置键 `enable_audience_adjustment` 控制是否乘入 `daily_customers`，保证基线单测可控透明）；
     - `audience_fit_score < 0.45` 触发 **`AUDIENCE_MISMATCH`（`medium`）**，`< 0.30` 触发 **`AUDIENCE_MISMATCH`（`high`）**。

3. **时段-业态对齐检测（Time-Slot Alignment）**
   - `evaluate_time_slot_fit(snapshot, category_key, profile_cfg)`：
     - 计算主营时段采样覆盖率 `coverage = |sampled_hours ∩ primary_hours| / |primary_hours|`；
     - **防误判守卫**：若 `len(sampled_hours) < 4` 或 `coverage < 0.30`（例如当前 mock 夹具仅含 17/18/19 三小时），返回 `status="insufficient_hours"` + 核实提示，**绝不误报 `TIME_SLOT_MISMATCH`**；
     - 覆盖充分时计算 `alignment_ratio = mean(primary_hours_index) / mean(all_sampled_hours_index)`：`< 0.75` 触发 **`TIME_SLOT_MISMATCH`（`medium`）**，`< 0.55` 触发 **`TIME_SLOT_MISMATCH`（`high`）**。
   - 同步在 `ria/location/provider.py` 将 `DEFAULT_HOURS` 扩充至覆盖早/午/下午茶/晚/夜宵代表时段 `(8, 9, 11, 12, 14, 15, 17, 18, 19, 20, 21)`（云睿小时客流接口支持逗号拼接多小时，单次调用完成、不增加积分消耗）。

#### 涉及文件
- 新增：`config/category_profiles.yaml`、`ria/revenue/fit.py`；
- 修改：`ria/revenue/model.py`、`ria/revenue/benchmarks.py`、`ria/location/provider.py`、`ria/report/risks.py`、`config/profile_rules.yaml`。

---

### 3.3 P0-3：供需分母竞争模型 + 同品牌蚕食预警

#### 设计要点

1. **供需分母（有效竞争负荷）与单调性证明**
   - 在 `ria/revenue/model.py` 中，先计算相对热度 `relative_heat`（再算竞争修正），引入需求支撑项：
     $$\text{demand\_support} = \text{clamp}\left(\text{relative\_heat}_{\text{base}}^{\gamma},\ 0.60,\ 2.50\right), \quad \gamma = 0.60\text{（可配置）}$$
     $$\text{effective\_load} = \frac{\text{raw\_load}}{\text{demand\_support}}, \quad \text{base} = \text{clamp}\left(\frac{1}{1 + e_{\text{comp}} \cdot \max(0,\ \text{effective\_load} - 1)},\ \text{floor},\ 1.0\right)$$
   - **两条关键数学性质**：
     1. **向后精确等价**：当 `relative_heat.base == 1.0`（单点未校准或固定客流测试）时，`demand_support == 1.0`，`effective_load == raw_load`，结果与原公式逐位一致；
     2. **严格单调不增**：固定客流（`relative_heat` 不变）时，同类密度/数量越高，`effective_load` 越大，竞争修正系数**严格单调不增且 $\le 1.0$**（100% 满足合规底线与 `test_revenue_adjustments.py`）；而跨商圈对比时，高客流核心商圈因 `demand_support > 1.0`，竞争惩罚显著轻于同密度的低客流商圈。
   - **四档集聚状态标签**（写入 `RevenueEstimate.extra["competition_analysis"]`）：
     - `sparse_unproven`（密度 < 2.0/km²）：同类供给稀少，需求尚未被市场充分验证；
     - `healthy_cluster`（密度 ≥ 2.0/km² 且 `effective_load ≤ 1.5`）：良性集聚，客流分母充沛；
     - `crowded`（`1.5 < effective_load ≤ 3.0`）：竞争拥挤，需差异化或强品牌；
     - `oversaturated`（`effective_load > 3.0`）：店均分母击穿，过密内卷风险高。

2. **同品牌蚕食预警（`SELF_CANNIBALIZATION`）**
   - 扫描 `snapshot.competition["items"]`，若 `profile.brand`（或 `params.brand_name`）非空且非占位词（复用 `builder.py` 的占位词表如「待定/未定」），对门店 `brand` 与 `name` 做规范化子串/清洗匹配：
     - 统计 `distance_m ≤ 500` 的同品牌门店数 $c_{500}$ 与 `distance_m ≤ 1000` 的同品牌门店数 $c_{1000}$（缺失 `distance_m` 时若 `radius_m ≤ 1000` 归入 1000m 桶）；
     - $c_{500} \ge 1$ → 触发 **`SELF_CANNIBALIZATION`（`high`）**；
     - $c_{500} == 0$ 且 $c_{1000} \ge 2$ → 触发 **`SELF_CANNIBALIZATION`（`medium`）**；
     - 证据列明匹配到的门店名称与距离，建议明确提示核实加盟合同中的**区域保护半径条款**。

#### 涉及文件
- `ria/revenue/model.py`（调整热力与竞争计算顺序，新增 `demand_support`、`effective_load`、`agglomeration_stage`）；
- `ria/revenue/benchmarks.py`（新增 `competition_demand_gamma`、`competition_demand_min/max` 等配置键）；
- `ria/report/risks.py` & `config/profile_rules.yaml`（新增 `SELF_CANNIBALIZATION`；升级 `COMPETITION_HIGH` 证据文本纳入店均负荷与集聚阶段）。

---

### 3.4 P0-4：三级决策门禁 + 逆向保本求解 + 招商话术照妖镜

#### 设计要点

1. **三层决策门禁（Decision Gate）**
   - 在 `config/profile_rules.yaml` 新增 `risk_tiers` 映射，覆盖全部 **21 类风险码**（原 16 类 + P0 新增 5 类：`PRICE_TIER_MISMATCH`、`AUDIENCE_MISMATCH`、`TIME_SLOT_MISMATCH`、`SELF_CANNIBALIZATION`、`CLAIM_OVER_OPTIMISTIC`）：

   | 门禁层级 | 标识 | 归属风险码（按 severity 分流） | 决策含义（条件式表达，不替代决策） |
   |---|---|---|---|
   | **🔴 红线拦截** | `hard_kill` | `PAYBACK_UNRECOVERABLE`、`NEGATIVE_MONTHLY_CASHFLOW`、`BREAK_EVEN_ABOVE_MEDIAN`、`RENT_RATIO_HIGH(high)`、`SELF_CANNIBALIZATION(high)`、`TIME_SLOT_MISMATCH(high)`、`AUDIENCE_MISMATCH(high)` | 当前假设下存在结构性硬伤，**不建议在现有条件下推进签约**，须先消除红线项或更换点位/店型 |
   | **🟡 可谈判优化** | `negotiable` | `BUDGET_OVER`、`PAYBACK_EXCEEDS_THRESHOLD`、`PESSIMISTIC_NEGATIVE_PROFIT`、`RENT_RATIO_HIGH(medium)`、`WORKING_CAPITAL_LOW`、`COMPETITION_HIGH`、`BREAK_EVEN_ABOVE_PESSIMISTIC`、`PRICE_TIER_MISMATCH`、`CLAIM_OVER_OPTIMISTIC`、`SELF_CANNIBALIZATION(medium)`、`TIME_SLOT_MISMATCH(medium)`、`AUDIENCE_MISMATCH(medium)` | 具备可谈空间，可通过谈租金/免租期、缩面积、压装修或补充安全垫改善后重算 |
   | **🔵 前置核实** | `verify_required` | `MOCK_DATA`、`SNAPSHOT_MISSING`、`LOCATION_UNCALIBRATED`、`COST_DEFAULTS_USED`、`COST_ITEM_MISSING`、`UNCONFIRMED_FIELDS` | 数据或参数尚未按实际核实，结论仅作量级参考，须先补齐核实项 |

   - `ria/report/risks.py` 新增 `classify_risk_tiers(risks, config=None) -> dict` 返回各层列表与门禁状态（`red_blocked` / `amber_negotiate` / `blue_verify_first` / `green_conditional`），写入 `ReportData.meta["decision_gate"]`。

2. **逆向保本与安全边际求解器（`ria/report/reverse_stress.py`）**
   纯确定性闭式数学求解，消费 `CalcResult`、`CostParams`、`RevenueEstimate`、`UserProfile`：
   - **最大可承受月租金 $r_{\max}$**（在用户画像目标回本周期 $T \in \{24, 36, 48\}$ 月内，**精确计入押金联动 $d \cdot r$**）：
     - 令 $M = R \cdot (1 - v)$ 为稳态月贡献毛利，$F_0 = F_{\text{total}} - r_{\text{curr}}$ 为不含月租金的固定成本，$I_0 = I_{\text{total}} - d \cdot r_{\text{curr}}$ 为不含租金押金的初始投入；
     - 要求 $\frac{I_0 + d \cdot r}{M - F_0 - r} \le T$ 且 $M - F_0 - r > 0$，解得：
       $$r_{\max} = \frac{T \cdot (M - F_0) - I_0}{T + d}$$
     - 输出 `max_affordable_rent`（元/月）、`rent_gap`（需砍租金金额）、`rent_cut_pct`（降租比例）；若 $r_{\max} \le 0$，返回 `None` 并明确说明「即使免租也无法在 $T$ 个月内回本，需优先改善营收或压降非租金成本」。
   - **目标回本所需最低日客流**与**客流安全边际率**：
     - $Q_{\text{target}} = \frac{F_{\text{total}} + I_{\text{total}} / T}{\text{days} \times \text{AOV} \times (1 - v)}$；
     - $\text{safety\_margin\_pct} = \frac{Q_{\text{base}} - Q_{\text{break\_even}}}{Q_{\text{base}}}$（负值明确表示低于保本线）。
   - **低谷期现金存活月数（Cash Runway）**：
     - 配置压力达成率 $\alpha_{\text{stress}} = 0.60$（`config/profile_rules.yaml::reverse_stress.stress_revenue_ratio`）；
     - 压力月净现金流 $CF_{\text{stress}} = R \cdot \alpha_{\text{stress}} \cdot (1 - v) - F_{\text{total}}$；
     - 若 $CF_{\text{stress}} < 0$，分别计算 `working_capital_runway_months = working_capital / (-CF_stress)` 与 `budget_buffer_runway_months = (working_capital + budget_remaining) / (-CF_stress)`；若 $CF_{\text{stress}} \ge 0$ 则标注「60% 营收压力下仍无月度现金净流出」。

3. **品牌方招商话术「照妖镜」（Franchise Claim Check）**
   - 读取 `CostParams.extras["franchise_claim"]`（可选字段：`daily_customers`、`monthly_revenue`、`payback_months`、`source_note`）；
   - `evaluate_franchise_claim(claim, calc, revenue, params)` 输出：
     - 宣称月营收（若只填日客流则按 `claimed_daily × AOV_base × days` 折算）；
     - 相对模型中位 / 高档的偏离倍数（`ratio_vs_base`、`ratio_vs_high`）；
     - 隐含月坪效（`implied_sales_per_sqm = claimed_monthly_revenue / store_area`）；
     - 当 `claimed_monthly_revenue > revenue.monthly_revenue.high` 或 `claimed_payback < optimistic_payback × 0.85` 时触发风险 **`CLAIM_OVER_OPTIMISTIC`**，并在报告中生成「招商口径核验」条目与尽调核实清单（要求提供 3 家普通非标杆门店近 6 个月真实 POS 流水与水电单）。

#### 涉及文件
- 新增：`ria/report/reverse_stress.py`；
- 修改：`config/profile_rules.yaml`、`ria/report/risks.py`、`ria/report/advice.py`、`ria/report/builder.py`、`ria/ui/views_calc.py`、`ria/ui/views_report.py`、`scripts/demo.py`、`docs/MODEL.md`、`docs/DEMO.md`。

---

## 4. 实施波次与文件归属

| 波次 | 范围 | 涉及文件 | 前置依赖 | 阶段自检 |
|---|---|---|---|---|
| **Wave A** | P0-1 相对校准 + P0-2 价格桶/客群/时段 | `config/category_profiles.yaml`、`ria/revenue/fit.py`、`ria/revenue/model.py`、`ria/revenue/benchmarks.py`、`ria/revenue/__init__.py`、`ria/location/provider.py`、`tests/unit/test_revenue_*.py` | 无 | `pytest tests/unit/test_revenue_*.py tests/unit/test_location_*.py` 全绿 |
| **Wave B** | P0-3 供需竞争/蚕食 + P0-4 门禁/逆向求解/招商核验 | `ria/revenue/model.py`、`ria/report/reverse_stress.py`、`ria/report/risks.py`、`ria/report/advice.py`、`ria/report/builder.py`、`config/profile_rules.yaml`、`tests/unit/test_report_*.py` | Wave A | `pytest tests/unit/test_report_*.py tests/unit/test_revenue_*.py` 全绿 |
| **Wave C** | UI 透出 + Demo 联动 + 文档定稿 + 全量验收 | `ria/ui/flows.py`、`ria/ui/views_calc.py`、`ria/ui/views_report.py`、`scripts/demo.py`、`docs/MODEL.md`、`docs/DEMO.md`、`tests/ui/`、`tests/acceptance/` | Wave B | 全量 `pytest` + 覆盖率 + `bash scripts/smoke.sh` 6/6 PASS |

---

## 5. 量化验收指标（Acceptance Criteria）

### 5.1 业务决策有效性验收（AC-1 ~ AC-8）

| 编号 | 验收项 | 量化通过标准 | 自动化验证载体 |
|---|---|---|---|
| **AC-1** | 多点位客流排序恢复（无倒挂） | 对春熙路商场 mock（$283.2\text{k}/\text{km}^2$）与建设路社区 mock（$102.7\text{k}/\text{km}^2$）执行 `estimate_batch` 后：`mall.calibration == "peer_relative"`、`mall.relative_heat.base > community.relative_heat.base`、且 `mall.daily_customers.base > community.daily_customers.base`；相对热度夹紧在 `[0.55, 1.85]` 内无失真膨胀。 | `tests/unit/test_revenue_peer_calibration.py` + `scripts/demo.py` |
| **AC-2** | 围栏面积密度归一化 | 构造客流密度完全相同的 1000m 与 500m 两个圆形围栏（原始指数差 4 倍），经 `estimate_batch` 校准后两者的 `relative_heat.base` 相对误差 **< 1%**。 | `tests/unit/test_revenue_peer_calibration.py` |
| **AC-3** | 单点防呆底线不退化 | 单点无参考店、无显式锚点、无对照点、无行政区基准调用 `estimate(snap, profile, params)` 时，仍返回 `calibration == "uncalibrated"`、`relative_heat.base == 1.0` 及完整未校准警告。 | 现有 `tests/unit/test_revenue_t2_fixtures.py` 100% PASS |
| **AC-4** | 餐饮价格区间桶解析与错配检测 | 使用 `mall.json` / `community.json` 时，`extra["consumption_profile_key"] == "dining_consumption_level"`，产出合法 `expected_dining_spend`；火锅（客单价 ~80 元）落在 `0-49` 占比 ≥ 75% 的低消费快照时触发 `PRICE_TIER_MISMATCH`。原有 `high/low` 标签用例行为不变。 | `tests/unit/test_revenue_fit.py` + 现有 `test_revenue_adjustments.py` |
| **AC-5** | 客群 TGI 与时段错配识别（含防误判） | ① 年轻群体占比低且奶茶偏好低的快照 → 触发 `AUDIENCE_MISMATCH`；② 含早/午/晚全时段采样且仅 20–23 点高客流的快照用于早餐店 → 触发 `TIME_SLOT_MISMATCH`；③ 仅含 `17/18/19` 三小时的既有夹具 → 返回 `status="insufficient_hours"`，**不误报** `TIME_SLOT_MISMATCH`。 | `tests/unit/test_revenue_fit.py` + `tests/unit/test_report_risks.py` |
| **AC-6** | 供需分母竞争 + 同品牌蚕食预警 | ① 固定客流不变、密度递增 → `competition_adjustment` 仍严格单调不增且 $\le 1.0$；② 高客流+高密度点位的竞争系数严格高于低客流+同密度点位；③ `competition.items` 含 500m 内同品牌门店时触发 `SELF_CANNIBALIZATION(high)`；品牌为「待定」时不误报。 | 现有 `test_revenue_adjustments.py` + `tests/unit/test_revenue_competition_v2.py` |
| **AC-7** | 逆向保本闭式解析解精度 | 将 `reverse_stress` 反算出的 `max_affordable_rent`（含 `deposit_months` 押金联动）代回 `ria.calc.compute()` 重算，得到的静态回本 `payback_months` 与目标回本阈值 $T$ 偏差 **< 0.01 个月**；免租仍不可回本时返回 `None` + 中文说明；60% 营收压力下的 `cash_runway_months` 数值与手工核算一致。 | `tests/unit/test_report_reverse_stress.py` |
| **AC-8** | 三层门禁与招商话术照妖镜 | ① 全部 21 类风险码 100% 映射到 `hard_kill / negotiable / verify_required` 无遗漏；② 填入高于 `revenue.monthly_revenue.high` 的 `franchise_claim` 触发 `CLAIM_OVER_OPTIMISTIC` 并输出偏离倍数与隐含坪效；③ `ReportData.markdown` 包含三层门禁汇总、逆向底线三数及（可选）招商口径核验段落，且 Streamlit AppTest 正常渲染。 | `tests/unit/test_report_decision_gate.py` + `tests/ui/test_app_views.py` |

### 5.2 安全、合规与透明性验收（AC-9 ~ AC-11）

| 编号 | 验收项 | 量化通过标准 |
|---|---|---|
| **AC-9** | 禁用词零命中与非决策替代 | 新增报告段落、门禁文案、逆向求解说明、招商核验文案全量通过 `FORBIDDEN_ABSOLUTE_WORDS` 检测（**0 命中**），保留固定免责声明「不构成投资建议」。 |
| **AC-10** | 配置化与来源可追溯 | 所有新增阈值与系数均来自 `config/category_profiles.yaml`、`config/profile_rules.yaml` 或 `ria/revenue/benchmarks.py`；新增估算假设均挂 `SourceRef` 并在报告附录生成 `[S#]` 索引。 |
| **AC-11** | 离线安全与零凭证泄露 | 默认离线模式零外网调用、0 MCP 积分消耗；`tests/acceptance/test_acceptance_security.py` 全 PASS；`scripts/smoke.sh` 第 6 步密钥扫描通过。 |

### 5.3 工程质量与回归验收（AC-12 ~ AC-14）

| 编号 | 验收项 | 量化通过标准 | 验证命令 |
|---|---|---|---|
| **AC-12** | 旧基线与全量回归 | `python3 main.py` 基线输出 0 偏差；原有 **911 条测试全部通过**（0 xfailed），新增 P0 测试 **≥ 60 条**（总通过用例 ≥ 970）。 | `uv run python main.py && uv run python -m pytest -q` |
| **AC-13** | 覆盖率达标 | 新增模块 `ria/revenue/fit.py`、`ria/report/reverse_stress.py` 行覆盖率 **≥ 90%**；`ria/` 总体覆盖率维持 **≥ 87%**。 | `uv run python -m pytest -q --cov=ria --cov-report=term-missing` |
| **AC-14** | 端到端冒烟与文档一致 | `bash scripts/smoke.sh` **6/6 PASS**；`docs/MODEL.md`、`docs/DEMO.md` 与新口径、实测数字完全同步。 | `bash scripts/smoke.sh` |

---

## 6. 实施前待确认的 3 个轻量设计选项

1. **P0-2 客群匹配系数默认行为**：建议 `audience_fit` 默认输出独立评分 + `AUDIENCE_MISMATCH` 风险，且以温和系数 `[0.90, 1.10]` 参与日客流修正（缺客群画像时为 1.0）；如希望首版更保守，可设为默认仅诊断预警、配置 opt-in 才乘入客流。
2. **P0-1 行政区基准在真实 MCP 模式下的默认开关**：建议 `RIA_LOCATION_DISTRICT_BASELINE` 默认 `0`（不额外消耗 1 次行政区 MCP 积分），需要单点半校准时置 `1` 启用；多候选点对比则默认免费走 `peer_relative`。
3. **P1 规划衔接**：确认本 P0 文档后，可选择先按 Wave A→B→C 落地 P0，或先同步落库 `docs/plans/P1_DECISION_UPGRADE_PLAN.md` 一并评审。
