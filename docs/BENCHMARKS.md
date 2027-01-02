# 策略模块离线基准评测与公开数据集回测指南（BENCHMARKS）

> 适用范围：量化评估 `ria/revenue/`（位置→营收推算、双渠道产能、投后自校准）、`ria/calc/`（单店 UE、淡旺季现金流、蒙特卡洛、合同生命周期 NPV/IRR）与 `ria/report/`（30 类风险引擎、三层门禁、多候选点位帕累托排序）的商业决策质量。
>
> 免责口径：本评测集与回测脚本仅用于验证策略模型在不同商业情景下的风控区分度、回本拟合误差与排序一致性；所有招股书/行业报告均值与闭店复盘样本均为历史非实时参考，**不代表任何具体品牌收益承诺，不构成投资建议**。

---

## 1. 为什么采用「分层对口评测」架构

餐饮选址与投资决策存在典型的**行业数据断层**：

1. **公开竞赛/学术数据集**（Kaggle TFI / Recruit / 阿里云天池口碑 / Yelp）具备**真实客流时序、POI 竞品密度、年营收或门店倒闭标签**，但**缺少房租、装修 CapEx、食材率与租约递增条款**；
2. **上市餐企招股书经审计单店模型与闭店复盘账本**具备**完整单店 P&L、初始投入明细、真实回本周期与致死机制**，但缺少统一口径的线上客流相对指数。

因此项目采用 **「16 个全品类历史门店黄金样本（内置离线即跑） + 3 类外部公开数据集 CSV 适配器（按需接入）」** 的双层评测体系：

| 评测套件 | 代码入口 | 数据源 | 核心量化指标 | 建议达标线 |
|---|---|---|---|---|
| **套件 1：风控门禁混淆矩阵** | `run_gate_confusion_suite` | `benchmarks/historical_store_cases.json`（9 正 + 7 负） | 负样本红线召回率（`red_blocked` Recall） / 正样本红线误杀率（FPR） / 预期风险码命中率 | Recall >= 85% / **FPR == 0%** / 命中率 >= 85% |
| **套件 2：单店 UE 与生命周期拟合** | `run_ue_fit_suite` | 9 类招股书/年报健康门店样本（`P-01..P-09`） | 生命周期回本中值误差（Payback MAE） / 净利率误差（Margin MAE） / 蒙特卡洛覆盖率 | Payback MAE <= 3.0 月 / Margin MAE <= 3.0 pp / 覆盖率 >= 80% |
| **套件 3：多点位排序与帕累托纯净度** | `run_ranking_suite` | 6 大品类正负配对组（`R-01..R-06`）+ Mock 全链路 `screen_sites` | 正负配对 Pairwise 胜率 / Spearman $\rho$ / 帕累托前沿零红线纯净度 | Pairwise >= 85% / $\rho \ge 0.65$ / **Purity == 100%** |
| **套件 4：P2-3 投后实绩自校准增益** | `run_calibration_gain_suite` | 3 组 12 个月经营轨迹（高估/低估/首月大促脉冲，`C-01..C-03`） | 前 3 月实绩校准后第 4–12 月留出集 **MAPE 相对下降率** + 未确认不生效护栏 | 贝叶斯相对下降 >= 20% / 护栏 100% 通过 |
| **套件 5：品类默认先验与产能上限审计** | `run_prior_and_capacity_audit` | `CATEGORY_BENCHMARKS` + `category_profiles.yaml` vs 招股书样本 | 先验日营收 / 招股书日营收比值、高标准化模型 `Q_max` 面积超限诊断 | 诊断输出（指导先验与产能调参） |

---

## 2. 一键运行离线黄金评测

全程强制离线（`LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none`，0 网络请求、0 MCP 积分消耗）：

```bash
# 1) 直接在终端打印 Markdown 策略体检成绩单
.venv/bin/python scripts/eval_strategy_benchmark.py

# 2) 导出 JSON 结构化评测结果到 data/（data/ 已被 git 忽略）
.venv/bin/python scripts/eval_strategy_benchmark.py --format json --out data/strategy_scorecard.json

# 3) 运行自动化回归单测（固化核心门禁零误杀、高召回与排序一致性基线）
.venv/bin/python -m pytest tests/unit/test_strategy_benchmark.py -q
```

---

## 3. 内置 16 个历史门店正负基准样本（6 大品类全覆盖）

文件位置：`benchmarks/historical_store_cases.json`

### 3.1 正样本（9 个，港股/美股/A 股招股书、年报及行业报告健康单店原型）

- **`P-01`（`milk_tea`）古茗风格·二三线街铺标准茶饮加盟店**：38㎡，前期 CapEx ~35 万（另配 12 万备用流动资金），实收日均 390 杯 × 15.0 元，披露回本 12–18 个月、经营利润率 ~20%。
- **`P-02`（`milk_tea`）蜜雪冰城风格·下沉市场高周转平价茶饮街铺**：36㎡，实收日均 680 杯 × 6.6 元，低线租金占比 <8%，披露回本 10–16 个月。
- **`P-03`（`milk_tea`）茶百道风格·高外卖占比城区茶饮加盟店**：35㎡，50% 外卖占比对应综合平台扣点 9.5% + 高包材支出，披露回本 13–19 个月。
- **`P-04`（`milk_tea`）霸王茶姬风格·购物中心高店效原叶鲜奶茶店**：68㎡，月实收 ~44.5 万（对应月 GMV ~51 万），含商场 8% 抽成取高条款，披露回本 10–16 个月。
- **`P-05`（`coffee`）瑞幸风格·写字楼快取咖啡小店**：32㎡，重自动化咖啡设备 + 41% 原材料成本率，日均 370 杯 × 15.8 元，披露回本 13–20 个月。
- **`P-06`（`fast_food`）老乡鸡/大米先生风格·商场负一楼中式现炒快餐店**：135㎡，14 名员工，日销 1.3 万元，食材率 42%、租售比 ~7.2%，披露回本 13–20 个月。
- **`P-07`（`hotpot`）呷哺呷哺风格·一人一锅紧凑型商场小火锅**：160㎡，10 月秋冬旺季切入开业，人均 61 元 × 235 人次/日，披露回本 14–22 个月。
- **`P-08`（`breakfast`）巴比食品风格·20㎡ 社区早餐包子夫妻加盟店**：22㎡，CapEx ~13 万，日均 310 单 × 9.2 元，食材率 49%，披露回本 8–14 个月。
- **`P-09`（`bakery`）泸溪河/社区现烤风格·轻量化街铺新中式烘焙店**：48㎡，冷冻面团轻后厨 + 合理街铺租金，日销 ~6,500 元，披露回本 13–20 个月。

### 3.2 负样本（7 个，真实闭店复盘账本与特许经营纠纷典型败局）

- **`N-01`（`milk_tea`）快招奶茶割韭菜店**：招商吹嘘“4 个月回本、月入 12.6 万”，合同 12 个月短授权、0 区域保护、不可退押金、物料加价 6pp，热度退去后日销 675 元。
- **`N-02`（`coffee`）情怀重资产独立咖啡小店**：社区背街 42㎡ 砸入逾 20 万装修与进口设备，日均仅 30 杯 × 22 元，租金占营收超 50%。
- **`N-03`（`bakery`）网红新中式烘焙商场重资产店**（虎头局/墨茉闭店复盘原型）：核心商场 92㎡ 前店后厂，底租 6.5 万/月 + 13% 抽成 + 年递增 7%，网红期退潮后日销腰斩至 7,200 元。
- **`N-04`（`fast_food`）高转让费同街内卷面馆**：8 万转让费 + 2.1 万月租 + 3 名员工社保，价格战把客单压至 15.5 元（日销 1,627 元）。
- **`N-05`（`hotpot`）300㎡ 重装大火锅 5 月淡季开业断流店**：重装耗尽预算仅留 4.5 万流动资金，5 月入夏淡季（季节系数 0.74–0.82）叠加 4 个月爬坡与装修空烧，资金链提前击穿。
- **`N-06`（`milk_tea`）二房东短租空烧茶饮铺（P2-2 专项消融样本）**：稳态月净利率 +12.7%、静态回本 26.4 个月（仅靠 P0 静态规则不会判红线），但剩余租期仅 22 个月、免租仅 0.5 个月（装修耗 2.5 个月）、次年递增 10% 且押金不退，生命周期真实回本拉长至 45.0 个月、NPV = -18.9 万元，被 P2-2 `LEASE_SHORTER_THAN_PAYBACK` 精准红线拦截。
- **`N-07`（`breakfast`）纯写字楼 CBD 高底租包子铺**：双休空城导致有效营业天数仅 22 天/月，10 元低客单无法覆盖 1.9 万月租。

---

## 4. 接入外部公开数据集回测方法

下载下列任一公开数据集 CSV 后，无需安装任何新依赖即可直接传入 `scripts/eval_strategy_benchmark.py`：

1. **Kaggle — TFI Restaurant Revenue Prediction**（`https://www.kaggle.com/c/restaurant-revenue-prediction`）
   ```bash
   .venv/bin/python scripts/eval_strategy_benchmark.py \
     --kaggle-tfi-csv /path/to/restaurant-revenue-prediction/train.csv
   ```
   输出各 `City Group` 内 `estimate_batch` 预测营收与真实年营收的 **Spearman $\rho$** 与 **Top-3 命中率**。

2. **Kaggle — Recruit Restaurant Visitor Forecasting**（`https://www.kaggle.com/c/recruit-restaurant-visitor-forecasting`）
   ```bash
   .venv/bin/python scripts/eval_strategy_benchmark.py \
     --recruit-visit-csv /path/to/air_visit_data.csv \
     --recruit-store-csv /path/to/air_store_info.csv
   ```
   输出真实周末/工作日客流比、12 个月经验季节曲线与 `category_profiles.yaml` 的余弦相似度，以及用前 3 个月实绩执行 P2-3 `compute_empirical_calibration` 后在后续月份上的真实 **MAPE 下降率**。

3. **阿里云天池 — IJCAI-17 口碑商家客流量预测**（`https://tianchi.aliyun.com/competition/entrance/231591`）
   将 `user_pay` 按天聚合为 `shop_id,date,visitors,cate_name,per_pay` CSV 后执行：
   ```bash
   .venv/bin/python scripts/eval_strategy_benchmark.py \
     --koubei-daily-csv /path/to/koubei_daily.csv
   ```
   输出中国本土餐饮门店在 P2-3 自校准前后的留出集 MAPE 对比。

4. **国内真实商圈端到端回测（云睿 MCP 受控录制）**
   若已有已知真实盈亏结局的国内候选铺位，可参考 `docs/FIXTURES.md` 使用 `scripts/record_fixtures.py` 录制快照落盘为离线夹具，纳入 `flows.screen_sites` 回测套件，避免重复消耗 MCP 积分。

---

## 5. 当前基线实测成绩单与 4 条关键策略发现

在当前代码基线上运行 `.venv/bin/python scripts/eval_strategy_benchmark.py` 的实测结果：

- **风控门禁混淆矩阵**：负样本红线召回率 **100.0%（7/7）**，健康正样本红线误杀率 **0.0%（0/9）**，预期核心死因风险码命中率 **100.0%**；其中 `N-06` 验证了 P2-2 合同生命周期相对 P0 静态风控的增量红线识别价值。
- **生命周期回本与利润率拟合**：9 个招股书正样本的生命周期回本误差 **Payback MAE = 2.93 个月**，净利率误差 **Margin MAE = 2.25 pp**，蒙特卡洛区间覆盖率 **100.0%**。
- **多点位排序与帕累托前沿**：6 大品类配对组 **Pairwise 胜率 = 100.0%**、**平均 Spearman $\rho = 1.000$**、**帕累托前沿纯净度 = 100.0%**。
- **P2-3 投后实绩回流自校准**：前 3 个月实绩触发经验贝叶斯收缩（$k=6$）使留出集 MAPE 相对下降 **33.1%**；单店实绩转 `ReferenceStore` 反哺同品牌新点位使留出集 MAPE 相对下降 **77.0%**；未显式确认时 `effective_factor=1.0` 护栏 100% 生效。

### 评测暴露出的 4 条真实策略校准洞察（供后续迭代调优）

1. **无参考店时的默认先验（`CATEGORY_BENCHMARKS`）偏向「独立个体小店保守水位」（约为头部连锁中位日销的 0.30x–0.54x）**：评估品牌连锁加盟店时，务必提供同品牌参考店（`ReferenceStore`）或启用同城批量 `peer_relative` 校准，否则默认先验会系统性低估连锁品牌客流。
2. **高标准化快出杯连锁（如蜜雪冰城 680 杯/36㎡、瑞幸快取 370 杯/32㎡、巴比外带早餐 310 单/22㎡）真实坪效高于通用手工店默认面积产能上限 `max_orders_per_sqm_day`**：在接入位置模型开启 `cap_at_capacity` 时，建议对高度自动化/纯外带窗口店型通过 `params.extras["channel_model"]` 上调面积产能系数。
3. **账面备用流动资金（`working_capital`）口径差异**：`ria/calc/engine.py` 将 `working_capital` 计入 `total_initial_investment`（全占用资金保守视角），同时 `WORKING_CAPITAL_LOW` 要求预留 `3 × 固定月成本`；因此与品牌方招股书“纯硬件 CapEx 回本周期”对标时，系统展示的全口径回本天然会比招商口径保守约 2–5 个月。
4. **健康门店默认无位置快照时会带 `SNAPSHOT_MISSING`（`blue_verify_first`）或因备用金 < 3 个月固定成本带 `WORKING_CAPITAL_LOW`（`amber_negotiate`）**：两者均属于温和提示/可优化项而非 `red_blocked`，符合审慎投资顾问定位。
