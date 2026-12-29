"""位置数据参数前置校验（按「云睿 MCP 核心能力介绍」与工具注册文档口径）。

所有越界 / 非法输入都抛 :class:`ria.contracts.RiaValidationError`，消息为中文可读。

校验范围（与 ``docs/notes/T2.md`` 第 2 节对应）：
- 统计月份 ``YYYYMM``（01–12）
- 自定义围栏：圆形半径 0.1–5 km；闭合多边形面积 0.005–80 km²
- 点位类区域：圆形半径 0.1–3 km；闭合多边形面积 0.005–30 km²
- 分类 / 品牌代码：分类 2–6 位数字；品牌大写字母或数字；最多 10 个；不能为空
- 查询时段：0–23 的整数，最多 24 个
- 步行可达圈：1–30 分钟；驾车等时 ≤120 分钟 / 等距 ≤100 km
- 网格尺度：100 / 500 / 1000 米（行政区仅 1000 米）
- ``poiDetail`` 明细上限 200 条
- 画像标签：非空、逗号分隔、单次不超过上限（围栏 20 项）
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Sequence

from ria.contracts import RiaValidationError

# ---- 常量（来源：能力介绍 HTML 输入说明 + MCP tools/list 的 inputSchema）----

MONTH_PATTERN = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])$")
CATEGORY_CODE_PATTERN = re.compile(r"^\d{2,6}$")
BRAND_CODE_PATTERN = re.compile(r"^[0-9A-Z]+$")
PROFILE_TAG_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")

STATS_TYPES: tuple[str, ...] = ("home", "work", "permanent", "active")
DAY_TYPES: tuple[str, ...] = ("allday", "weekday", "weekend", "holiday")
REGION_TYPES: tuple[str, ...] = ("circle", "aoi", "wkt", "adcode")
FENCE_TYPES: tuple[str, ...] = ("circle", "wkt")
GRID_SCALES: tuple[int, ...] = (100, 500, 1000)
POI_FIELDS: tuple[str, ...] = (
    "poi_id",
    "poi_name",
    "poi_addr",
    "adcode",
    "category_ids_6",
    "category_ids_2",
    "category_ids_4",
    "category_names",
    "brand_codes",
    "brand_names",
    "lng_lat",
)
DEFAULT_POI_FIELDS: tuple[str, ...] = ("poi_id", "poi_name", "poi_addr", "category_names", "lng_lat")

MAX_CODES = 10
MAX_HOURS = 24
MAX_POI_DETAIL = 200
MAX_FENCE_PROFILES = 20
DEFAULT_PROFILES: tuple[str, ...] = (
    "uv",
    "age",
    "sex",
    "consumption_level",
    "dining_consum_level",
    "poi_m_food",
)

FENCE_RADIUS_KM = (0.1, 5.0)
FENCE_AREA_KM2 = (0.005, 80.0)
POI_RADIUS_KM = (0.1, 3.0)
POI_AREA_KM2 = (0.005, 30.0)
WALK_MINUTES = (1, 30)
DRIVE_MINUTES_MAX = 120
DRIVE_DISTANCE_KM_MAX = 100

_CIRCLE_WKT_PATTERN = re.compile(
    r"^CIRCLE\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)$",
    re.IGNORECASE,
)


def _fmt(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


# ---------------------------------------------------------------------------
# 月份 / 坐标 / 半径 / 面积
# ---------------------------------------------------------------------------


def validate_month(month: Any) -> str:
    """校验统计月份 ``YYYYMM``，返回规范化字符串。"""
    if month is None or isinstance(month, bool):
        raise RiaValidationError("统计月份不能为空，应为 YYYYMM（例如 202609）")
    text = str(month).strip()
    if not text:
        raise RiaValidationError("统计月份不能为空，应为 YYYYMM（例如 202609）")
    if isinstance(month, int):
        # 允许直接传整数月份（热力类工具的 ds 为整数），统一转字符串
        text = f"{month:06d}"
    if not MONTH_PATTERN.match(text):
        raise RiaValidationError(
            f"统计月份格式非法：{_fmt(month)!r}，应为 YYYYMM 且月份在 01–12 之间（例如 202609）"
        )
    return text


def validate_longitude(value: Any, label: str = "经度") -> float:
    try:
        lon = float(value)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"{label}必须是数字：{value!r}") from exc
    if not (-180.0 <= lon <= 180.0):
        raise RiaValidationError(f"{label}超出合法范围（-180~180）：{_fmt(value)}")
    return lon


def validate_latitude(value: Any, label: str = "纬度") -> float:
    try:
        lat = float(value)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"{label}必须是数字：{value!r}") from exc
    if not (-90.0 <= lat <= 90.0):
        raise RiaValidationError(f"{label}超出合法范围（-90~90）：{_fmt(value)}")
    return lat


def validate_xy(xy: Any) -> tuple[float, float]:
    """校验「经度,纬度」字符串或二元组。"""
    if isinstance(xy, str):
        parts = [p.strip() for p in xy.split(",")]
        if len(parts) != 2:
            raise RiaValidationError(f"中心点坐标格式非法：{xy!r}，应为「经度,纬度」")
        return validate_longitude(parts[0]), validate_latitude(parts[1])
    if isinstance(xy, Sequence) and len(xy) == 2:
        return validate_longitude(xy[0]), validate_latitude(xy[1])
    raise RiaValidationError(f"中心点坐标格式非法：{xy!r}，应为「经度,纬度」")


def radius_bounds_km(scope: str = "fence") -> tuple[float, float]:
    if scope not in ("fence", "poi"):
        raise RiaValidationError(f"半径口径类型非法：{scope!r}（可选 fence / poi）")
    return FENCE_RADIUS_KM if scope == "fence" else POI_RADIUS_KM


def area_bounds_km2(scope: str = "fence") -> tuple[float, float]:
    if scope not in ("fence", "poi"):
        raise RiaValidationError(f"面积口径类型非法：{scope!r}（可选 fence / poi）")
    return FENCE_AREA_KM2 if scope == "fence" else POI_AREA_KM2


def validate_radius_km(radius_km: Any, *, scope: str = "fence", label: str = "半径") -> float:
    """校验半径（公里）：围栏 0.1–5 km，点位 0.1–3 km。"""
    low, high = radius_bounds_km(scope)
    try:
        value = float(radius_km)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"{label}必须是数字（单位公里）：{radius_km!r}") from exc
    if math.isnan(value) or math.isinf(value):
        raise RiaValidationError(f"{label}非法：{radius_km!r}")
    if value <= 0:
        raise RiaValidationError(f"{label}必须大于 0 公里（合法范围 {low}–{high} 公里），收到 {_fmt(value)}")
    if not (low <= value <= high):
        raise RiaValidationError(
            f"{label}超出合法范围：{_fmt(value)} 公里，允许 {low}–{high} 公里"
        )
    return value


def validate_radius_m(radius_m: Any, *, scope: str = "fence", label: str = "半径") -> float:
    """校验半径（米），返回校验后的米数。"""
    try:
        value_m = float(radius_m)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"{label}必须是数字（单位米）：{radius_m!r}") from exc
    validate_radius_km(value_m / 1000.0, scope=scope, label=label)
    return value_m


def wkt_area_km2(wkt: str) -> float:
    """估算围栏面积（km²）。

    支持两种写法：
      - ``CIRCLE(经度 纬度, 半径米)``（本项目 SiteSpec.wkt 常用的圆形容器）
      - AMap 闭合多边形坐标串 ``x1 y1,x2 y2,...,x1 y1``（可带 ``POLYGON((...))`` 包裹）
    """
    text = (wkt or "").strip()
    if not text:
        raise RiaValidationError("围栏坐标串（wkt）不能为空")
    circle = _CIRCLE_WKT_PATTERN.match(text)
    if circle:
        validate_longitude(circle.group(1), "圆心经度")
        validate_latitude(circle.group(2), "圆心纬度")
        radius_m = float(circle.group(3))
        if radius_m <= 0:
            raise RiaValidationError("CIRCLE 围栏半径必须大于 0 米")
        return math.pi * (radius_m / 1000.0) ** 2

    body = text
    polygon = re.match(r"^POLYGON\s*\(\((.*)\)\)$", body, re.IGNORECASE | re.DOTALL)
    if polygon:
        body = polygon.group(1)
    pairs: list[tuple[float, float]] = []
    for token in body.split(","):
        parts = token.strip().split()
        if len(parts) < 2:
            raise RiaValidationError(
                f"围栏坐标串格式非法：{token.strip()!r}，应为「经度 纬度」并用英文逗号分隔多个点"
            )
        pairs.append((validate_longitude(parts[0]), validate_latitude(parts[1])))
    if len(pairs) < 4:
        raise RiaValidationError("围栏多边形至少需要 4 个坐标点，且首尾闭合")
    if pairs[0] != pairs[-1]:
        raise RiaValidationError("围栏多边形坐标串必须首尾闭合（第一个点与最后一个点相同）")
    lat0 = sum(p[1] for p in pairs) / len(pairs)
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.574
    xs = [p[0] * kx for p in pairs]
    ys = [p[1] * ky for p in pairs]
    total = 0.0
    for i in range(len(pairs) - 1):
        total += xs[i] * ys[i + 1] - xs[i + 1] * ys[i]
    return abs(total) / 2.0


def validate_wkt(wkt: str, *, scope: str = "fence") -> float:
    """校验闭合多边形 / CIRCLE 坐标串的面积范围，返回面积（km²）。"""
    low, high = area_bounds_km2(scope)
    area = wkt_area_km2(wkt)
    if not (low <= area <= high):
        raise RiaValidationError(
            f"围栏面积超出合法范围：{area:.4f} 平方公里，允许 {low}–{high} 平方公里"
        )
    return area


def validate_fence(
    fence_type: Any,
    *,
    xy: Any = None,
    radius_km: Any = None,
    wkt: str | None = None,
) -> dict[str, Any]:
    """校验自定义围栏（circle / wkt）并返回规范化参数。"""
    if fence_type not in FENCE_TYPES:
        raise RiaValidationError(
            f"围栏类型非法：{fence_type!r}，可选 circle（圆形）或 wkt（闭合多边形）"
        )
    if fence_type == "circle":
        if xy is None:
            raise RiaValidationError("圆形围栏必须提供中心点坐标（经度,纬度）")
        if radius_km is None:
            raise RiaValidationError("圆形围栏必须提供半径（0.1–5 公里）")
        lon, lat = validate_xy(xy)
        radius = validate_radius_km(radius_km, scope="fence", label="圆形围栏半径")
        return {"type": "circle", "xy": f"{lon},{lat}", "radius": radius}
    if not wkt:
        raise RiaValidationError("闭合多边形围栏必须提供坐标串（wkt）")
    area = validate_wkt(wkt, scope="fence")
    return {"type": "wkt", "wkt": wkt, "area_km2": area}


def validate_region_type(region_type: Any, *, allow_adcode: bool = True) -> str:
    if region_type not in REGION_TYPES:
        raise RiaValidationError(
            f"区域类型非法：{region_type!r}，可选 {', '.join(REGION_TYPES)}"
        )
    if region_type == "adcode" and not allow_adcode:
        raise RiaValidationError("行业分类查询不支持行政区范围（adcode），请改用圆形 / 商圈 / 围栏")
    return region_type


def validate_poi_region(
    region_type: Any,
    *,
    xy: Any = None,
    radius_km: Any = None,
    wkt: str | None = None,
    aoi_id: str | None = None,
    adcode: str | None = None,
    brand_or_category: str = "category",
) -> dict[str, Any]:
    """校验点位类查询的区域（半径 0.1–3 km / 面积 0.005–30 km²）。"""
    validate_region_type(region_type, allow_adcode=brand_or_category != "category")
    if region_type == "circle":
        if xy is None or radius_km is None:
            raise RiaValidationError("圆形区域必须同时提供中心点坐标与半径（0.1–3 公里）")
        lon, lat = validate_xy(xy)
        radius = validate_radius_km(radius_km, scope="poi", label="点位查询圆形半径")
        return {"type": "circle", "typeInfo": f"{lon},{lat},{_fmt(radius)}", "radius_km": radius}
    if region_type == "wkt":
        if not wkt:
            raise RiaValidationError("闭合多边形区域必须提供坐标串（wkt）")
        area = validate_wkt(wkt, scope="poi")
        return {"type": "wkt", "typeInfo": wkt, "area_km2": area}
    if region_type == "aoi":
        if not aoi_id:
            raise RiaValidationError("商圈（aoi）查询必须提供 aoiId")
        return {"type": "aoi", "typeInfo": str(aoi_id)}
    if not adcode:
        raise RiaValidationError("行政区（adcode）查询必须提供行政区编码")
    if not re.match(r"^\d{6}$", str(adcode)):
        raise RiaValidationError(f"行政区编码格式非法：{adcode!r}，应为 6 位数字")
    return {"type": "adcode", "typeInfo": str(adcode)}


# ---------------------------------------------------------------------------
# 代码 / 时段 / 画像 / 其他开关
# ---------------------------------------------------------------------------


def validate_category_code(code: Any) -> str:
    """校验单个行业分类代码：2–6 位数字。"""
    text = "" if code is None else str(code).strip()
    if not text:
        raise RiaValidationError("行业分类代码不能为空（应为 2–6 位数字）")
    if not CATEGORY_CODE_PATTERN.match(text):
        raise RiaValidationError(
            f"行业分类代码格式非法：{code!r}，应为 2–6 位数字（不能直接传中文名称）"
        )
    return text


def validate_brand_code(code: Any) -> str:
    """校验单个品牌代码：大写字母或数字。"""
    text = "" if code is None else str(code).strip()
    if not text:
        raise RiaValidationError("品牌代码不能为空（应为大写字母或数字组成的有效品牌码）")
    if not BRAND_CODE_PATTERN.match(text):
        raise RiaValidationError(
            f"品牌代码格式非法：{code!r}，应为大写字母或数字（不能直接传中文品牌名）"
        )
    return text


def _split_codes(codes: Any) -> list[str]:
    if codes is None:
        return []
    if isinstance(codes, str):
        return [c.strip() for c in codes.split(",") if c.strip()]
    if isinstance(codes, Iterable):
        out: list[str] = []
        for item in codes:
            if item is None:
                continue
            out.extend(part.strip() for part in str(item).split(",") if part.strip())
        return out
    return [str(codes).strip()]


def validate_codes(codes: Any, *, mode: str = "category") -> list[str]:
    """校验代码列表：非空、最多 10 个、格式合法，返回去重保序列表。"""
    if mode not in ("category", "brand"):
        raise RiaValidationError(f"代码类型非法：{mode!r}（可选 category / brand）")
    items = _split_codes(codes)
    if not items:
        raise RiaValidationError(
            "查询代码不能为空：请提供"
            + ("行业分类代码（2–6 位数字）" if mode == "category" else "品牌代码（大写字母或数字）")
        )
    if len(items) > MAX_CODES:
        raise RiaValidationError(f"最多支持 {MAX_CODES} 个代码，当前传入 {len(items)} 个")
    validator = validate_category_code if mode == "category" else validate_brand_code
    seen: list[str] = []
    for item in items:
        code = validator(item)
        if code not in seen:
            seen.append(code)
    return seen


def validate_hours(hours: Any) -> list[int]:
    """校验小时列表：0–23 的整数，最多 24 个，返回升序去重列表。"""
    if hours is None:
        raise RiaValidationError("查询时段（hours）不能为空，应为 0–23 的整数列表，如 11,12,17,18")
    if isinstance(hours, str):
        raw_items = [p.strip() for p in hours.split(",") if p.strip()]
    elif isinstance(hours, Iterable):
        raw_items = []
        for item in hours:
            raw_items.extend(p.strip() for p in str(item).split(",") if p.strip())
    else:
        raw_items = [str(hours)]
    if not raw_items:
        raise RiaValidationError("查询时段（hours）不能为空，应为 0–23 的整数列表")
    parsed: list[int] = []
    for item in raw_items:
        if not re.match(r"^\d{1,2}$", item):
            raise RiaValidationError(f"查询时段必须是 0–23 的整数：{item!r}")
        value = int(item)
        if not (0 <= value <= 23):
            raise RiaValidationError(f"查询时段超出范围（0–23）：{value}")
        if value not in parsed:
            parsed.append(value)
    if len(parsed) > MAX_HOURS:
        raise RiaValidationError(f"查询时段最多 {MAX_HOURS} 个，当前传入 {len(parsed)} 个")
    return sorted(parsed)


def validate_day_type(day_type: Any, *, label: str = "日期类型") -> str:
    if day_type not in DAY_TYPES:
        raise RiaValidationError(
            f"{label}非法：{day_type!r}，可选 {', '.join(DAY_TYPES)}"
            "（allday 整月 / weekday 工作日 / weekend 周末 / holiday 法定节假日）"
        )
    return day_type


def validate_stats_type(stats_type: Any) -> str:
    if stats_type not in STATS_TYPES:
        raise RiaValidationError(
            f"客群类型非法：{stats_type!r}，可选 {', '.join(STATS_TYPES)}"
            "（home 居住 / work 工作 / permanent 常驻 / active 活跃）"
        )
    return stats_type


def _split_profiles(profiles: Any) -> list[str]:
    if profiles is None:
        return []
    if isinstance(profiles, str):
        return [p.strip() for p in profiles.split(",") if p.strip()]
    if isinstance(profiles, Iterable):
        out: list[str] = []
        for item in profiles:
            if item is None:
                continue
            out.extend(part.strip() for part in str(item).split(",") if part.strip())
        return out
    return [str(profiles).strip()]


def validate_profiles(profiles: Any, *, max_items: int = MAX_FENCE_PROFILES) -> list[str]:
    """校验画像标签列表（英文逗号分隔，非空，数量上限）。"""
    items = _split_profiles(profiles)
    if not items:
        raise RiaValidationError(
            "画像标签（profile）不能为空，请显式选择维度，如 uv,age,sex,consumption_level"
        )
    if len(items) > max_items:
        raise RiaValidationError(f"画像标签最多 {max_items} 项，当前传入 {len(items)} 项")
    seen: list[str] = []
    for item in items:
        if not PROFILE_TAG_PATTERN.match(item):
            raise RiaValidationError(
                f"画像标签格式非法：{item!r}，应为英文小写标识（如 uv / age / consumption_level）"
            )
        if item not in seen:
            seen.append(item)
    return seen


def validate_poi_detail(poi_detail: Any = False) -> bool:
    """校验 poiDetail 开关（默认关闭；底层明细上限 200 条）。"""
    if poi_detail is None:
        return False
    if isinstance(poi_detail, bool):
        return poi_detail
    text = str(poi_detail).strip().lower()
    if text in ("true", "1", "yes", "y", "on"):
        return True
    if text in ("false", "0", "no", "n", "off", ""):
        return False
    raise RiaValidationError(f"poiDetail 开关非法：{poi_detail!r}，应为 true / false")


def validate_poi_fields(fields: Any) -> list[str]:
    """校验点位明细返回字段（默认每组核心字段）。"""
    if fields is None:
        return list(DEFAULT_POI_FIELDS)
    if isinstance(fields, str):
        items = [f.strip() for f in fields.split(",") if f.strip()]
    elif isinstance(fields, Iterable):
        items = []
        for item in fields:
            items.extend(part.strip() for part in str(item).split(",") if part.strip())
    else:
        items = [str(fields).strip()]
    if not items:
        raise RiaValidationError("点位明细 fields 不能为空，可选：" + ", ".join(POI_FIELDS))
    unknown = [f for f in items if f not in POI_FIELDS]
    if unknown:
        raise RiaValidationError(
            f"点位明细字段非法：{', '.join(unknown)}，可选：{', '.join(POI_FIELDS)}"
        )
    return items


def validate_poi_detail_limit(limit: Any, *, max_value: int = MAX_POI_DETAIL) -> int:
    """校验明细 / 数量条数上限（底层 poiDetail 最多 200 条）。"""
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"条数上限必须是正整数：{limit!r}") from exc
    if value <= 0:
        raise RiaValidationError(f"条数上限必须大于 0，收到 {value}")
    if value > max_value:
        raise RiaValidationError(f"条数上限不能超过 {max_value} 条，收到 {value}")
    return value


def validate_walk_minutes(minutes: Any) -> int:
    """校验步行时长：1–30 分钟整数。"""
    if isinstance(minutes, bool) or minutes is None:
        raise RiaValidationError("步行时长不能为空，应为 1–30 的整数（分钟）")
    try:
        value = int(str(minutes).strip())
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"步行时长必须是整数（分钟）：{minutes!r}") from exc
    low, high = WALK_MINUTES
    if not (low <= value <= high):
        raise RiaValidationError(f"步行时长超出合法范围：{value} 分钟，允许 {low}–{high} 分钟")
    return value


def validate_drive_condition(
    *, mode: str = "drive", radius: Any = 10, condition: str = "time_origin"
) -> dict[str, Any]:
    """校验驾车 / 骑行可达圈的出行方式与条件。

    mode: drive(1) / bike(2) / ebike(3)
    condition: time_origin(0) / dist_origin(1) / time_dest(2) / dist_dest(3)
    """
    modes = {"drive": 1, "bike": 2, "ebike": 3}
    conditions = {"time_origin": 0, "dist_origin": 1, "time_dest": 2, "dist_dest": 3}
    if mode not in modes:
        raise RiaValidationError(f"出行方式非法：{mode!r}，可选 drive（驾车）/ bike（自行车）/ ebike（电动车）")
    if condition not in conditions:
        raise RiaValidationError(
            f"出行条件非法：{condition!r}，可选 {', '.join(conditions)}"
        )
    try:
        value = int(radius)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"可达圈时长/距离必须是正整数：{radius!r}") from exc
    if value < 1:
        raise RiaValidationError(f"可达圈时长/距离必须 ≥ 1，收到 {value}")
    is_time = conditions[condition] in (0, 2)
    if mode == "drive":
        if is_time and value > DRIVE_MINUTES_MAX:
            raise RiaValidationError(
                f"驾车等时可达圈时长超出上限：{value} 分钟，最大 {DRIVE_MINUTES_MAX} 分钟"
            )
        if not is_time and value > DRIVE_DISTANCE_KM_MAX:
            raise RiaValidationError(
                f"驾车等距可达圈距离超出上限：{value} 公里，最大 {DRIVE_DISTANCE_KM_MAX} 公里"
            )
    return {
        "mode": mode,
        "mode_code": modes[mode],
        "condition": condition,
        "condition_code": conditions[condition],
        "radius": value,
    }


def validate_grid_scale(scale: Any, *, region_type: str = "circle") -> int:
    """校验网格尺度（米）：100 / 500 / 1000；行政区仅支持 1000。"""
    validate_region_type(region_type)
    try:
        value = int(scale)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"网格尺度必须是整数（米）：{scale!r}，可选 100 / 500 / 1000") from exc
    if value not in GRID_SCALES:
        raise RiaValidationError(
            f"网格尺度非法：{value}，可选 {', '.join(str(s) for s in GRID_SCALES)} 米"
        )
    if region_type == "adcode" and value != 1000:
        raise RiaValidationError("行政区（adcode）范围仅支持 1000 米网格")
    return value


def validate_cover_minutes(minutes: Any = 15, *, walk: bool = True) -> int:
    """步 / 骑行可达圈查询用的标准档位（MVP 默认同时查 10 / 15 分钟时用）。"""
    return validate_walk_minutes(minutes) if walk else int(minutes)
