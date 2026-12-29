"""T3 位置→经营假设模型的配置化基准与默认系数（模型假设，可被上层覆盖）。

口径说明（与 docs/notes/T3.md 一致）：
- 品类基准日客流区间 / 客单价区间是**配置化的示例基准**（kind=benchmark，带说明），
  不是官方统计；正式使用时可用参考店数据、用户输入或 ``params.extras["revenue_model"]`` 覆盖。
- ``anchor_traffic_index`` 是示例配置锚点（小尺度历史样例，**默认不生效**）：仅在显式 opt-in
  （``params.extras["revenue_model"]["use_category_anchor"] = True``）时才用于
  「相对热度 = (站点综合指数 ÷ 锚点)^弹性」。默认情况下，没有参考店或显式锚点（与候选点同尺度）
  时校准状态为 ``uncalibrated``、relative_heat=1.0 并给出警告，避免把示例小尺度锚点套到
  真实 MCP 的 10^5~10^6 量级指数上（G1 D1 修复）。
- 所有默认系数都只是模型假设，在 ``RevenueEstimate.assumptions`` 中逐条记录。
"""
from __future__ import annotations

from typing import Any

MODEL_VERSION = "t3-revenue-1.0"

DEFAULT_CATEGORY_KEY = "generic"

#: 品类别名 → 规范键（含中文 / 英文 / 常见组合写法）。
CATEGORY_ALIASES: dict[str, str] = {
    "奶茶": "milk_tea",
    "茶饮": "milk_tea",
    "奶茶/茶饮": "milk_tea",
    "新茶饮": "milk_tea",
    "饮品": "milk_tea",
    "milk_tea": "milk_tea",
    "咖啡": "coffee",
    "coffee": "coffee",
    "快餐": "fast_food",
    "简餐": "fast_food",
    "fast_food": "fast_food",
    "火锅": "hotpot",
    "hotpot": "hotpot",
    "早餐": "breakfast",
    "早餐店": "breakfast",
    "breakfast": "breakfast",
    "烘焙": "bakery",
    "面包": "bakery",
    "bakery": "bakery",
    "通用": "generic",
    "generic": "generic",
}

#: 品类基准（示例配置，非官方统计；可按品牌/城市/参考店覆盖）。
#: daily_customers 单位：人/日；average_order_value 单位：元/人。
CATEGORY_BENCHMARKS: dict[str, dict[str, Any]] = {
    "milk_tea": {
        "label": "奶茶/茶饮",
        "daily_customers": {"low": 100.0, "base": 145.0, "high": 200.0},
        "average_order_value": {"low": 12.0, "base": 16.0, "high": 22.0},
        "anchor_traffic_index": 800.0,
        "note": "示例配置：茶饮品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设，需同口径参考店/同城均值）",
    },
    "coffee": {
        "label": "咖啡",
        "daily_customers": {"low": 60.0, "base": 105.0, "high": 165.0},
        "average_order_value": {"low": 18.0, "base": 26.0, "high": 36.0},
        "anchor_traffic_index": 700.0,
        "note": "示例配置：咖啡品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设）",
    },
    "fast_food": {
        "label": "快餐/简餐",
        "daily_customers": {"low": 110.0, "base": 170.0, "high": 250.0},
        "average_order_value": {"low": 16.0, "base": 23.0, "high": 32.0},
        "anchor_traffic_index": 800.0,
        "note": "示例配置：快餐/简餐品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设）",
    },
    "hotpot": {
        "label": "火锅",
        "daily_customers": {"low": 30.0, "base": 55.0, "high": 90.0},
        "average_order_value": {"low": 55.0, "base": 80.0, "high": 115.0},
        "anchor_traffic_index": 600.0,
        "note": "示例配置：火锅品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设）",
    },
    "breakfast": {
        "label": "早餐",
        "daily_customers": {"low": 80.0, "base": 140.0, "high": 210.0},
        "average_order_value": {"low": 7.0, "base": 11.0, "high": 16.0},
        "anchor_traffic_index": 500.0,
        "note": "示例配置：早餐品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设）",
    },
    "bakery": {
        "label": "烘焙",
        "daily_customers": {"low": 50.0, "base": 95.0, "high": 150.0},
        "average_order_value": {"low": 16.0, "base": 25.0, "high": 38.0},
        "anchor_traffic_index": 650.0,
        "note": "示例配置：烘焙品类典型日客流与客单价区间；配置锚点仅显式 opt-in 时生效（示例假设）",
    },
    "generic": {
        "label": "通用餐饮",
        "daily_customers": {"low": 70.0, "base": 120.0, "high": 190.0},
        "average_order_value": {"low": 15.0, "base": 22.0, "high": 32.0},
        "anchor_traffic_index": None,
        "note": "示例配置：未识别品类时的通用餐饮基准；无配置锚点，需提供参考店/同城均值/显式锚点后才能校准",
    },
}

#: 营收模型默认系数（全部为模型假设；可通过 params.extras["revenue_model"] 覆盖）。
DEFAULT_MODEL_CONFIG: dict[str, Any] = {
    # 日型营业日历权重（按可用日型归一化；综合日指数 = Σ 权重 × 月均日指数）
    "day_type_weights": {"workday": 0.70, "weekend": 0.25, "holiday": 0.05},
    # 相对热度 = (站点综合指数 ÷ 基准指数) ** 弹性；区间按 ±uncertainty 展开
    "heat_elasticity": 0.80,
    "heat_uncertainty": 0.15,
    "heat_ratio_min": 0.20,
    "heat_ratio_max": 5.00,
    # 竞争修正：高于参考密度才温和下调，低于参考密度不给奖励（保证竞争增强不抬高营收）
    "competition_reference_density_per_km2": 6.0,
    "competition_reference_count": 20.0,
    "competition_elasticity": 0.12,
    "competition_floor": 0.70,
    "competition_band": 0.08,
    # 可达修正：步行 15 分钟覆盖面积相对参考面积的温和修正
    "walk_area_reference_km2": 1.50,
    "reach_elasticity": 0.20,
    "reach_min": 0.85,
    "reach_max": 1.10,
    "reach_band": 0.05,
    "reach_store_type_weights": {"mall": 0.5, "community": 1.0, "street": 0.8},
    # 客单价：消费水平画像修正（high - low 倾斜度 × 强度，封顶 ±max_adjustment）
    "aov_consumption_strength": 0.30,
    "aov_max_adjustment": 0.18,
    # 客单价锚点区间宽度：用户输入 / 参考店
    "aov_user_band": 0.10,
    "aov_reference_band": 0.10,
    # 参考店校准的固有不确定性区间
    "reference_uncertainty_band": 0.15,
    # 高峰时段识别：小时指数 ≥ 峰值 × 比例
    "peak_hour_threshold_ratio": 0.80,
    # 默认营业天数
    "operating_days_default": 30.0,
    "round_digits": 2,
}

#: 允许从覆盖配置中读取的键（其余键忽略，避免拼写错误静默生效）。
OVERRIDABLE_CONFIG_KEYS: tuple[str, ...] = tuple(DEFAULT_MODEL_CONFIG.keys())

#: 覆盖配置中用于指定基准指数的别名（显式优先级高于品类配置锚点）。
ANCHOR_OVERRIDE_KEYS: tuple[str, ...] = (
    "anchor_traffic_index",
    "anchor_index",
    "benchmark_traffic_index",
    "city_average_traffic_index",
)
