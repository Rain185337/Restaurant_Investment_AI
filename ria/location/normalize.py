"""把云睿 MCP（高德云图）原始返回归一化为 ``SiteSnapshot`` 规范结构。

归一化规则（与 ``docs/notes/T2.md`` 第 3 节一致，键名以 ``ria/contracts.py`` 的
``DEMOGRAPHIC_KEYS`` / ``COMPETITION_KEYS`` 为准）：

- ``uv`` → ``uv_index``（**相对指数，不是人数**）；
- ``age`` → ``age_distribution``（保留原始年龄档位键，值为 0–1 占比）；
- ``sex`` 的 ``女/男`` → ``gender_distribution`` 的 ``female/male``；
- ``consumption_level`` 的 ``高/中高/中/低`` → ``high/mid_high/mid/low``（四档，缺失档补 0.0）；
- ``dining_consum_level`` → ``dining_consumption_level``（保留价格段键，如 ``0-49`` 元/人）；
- ``store_m_food`` / ``poi_m_food`` / ``dining_preference`` → ``dining_preference``；
- ``data.tgi`` → ``tgi``（1.0 为城市基准，**不是百分比**，键为 ``profile:item``）；
- 其余未映射字段原样进 ``raw_metrics``（不丢数据）。

本模块为纯函数，不访问网络，可被单测直接覆盖。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from ria.contracts import DEMOGRAPHIC_KEYS

#: 性别中文 / 英文键 → 契约规范键
GENDER_ALIASES: dict[str, str] = {
    "女": "female",
    "女性": "female",
    "female": "female",
    "男": "male",
    "男性": "male",
    "male": "male",
}

#: 消费水平中文 / 英文键 → 规范键
CONSUMPTION_ALIASES: dict[str, str] = {
    "高": "high",
    "high": "high",
    "中高": "mid_high",
    "中高消费": "mid_high",
    "mid_high": "mid_high",
    "中": "mid",
    "mid": "mid",
    "中低": "mid_low",
    "中低消费": "mid_low",
    "mid_low": "mid_low",
    "低": "low",
    "low": "low",
}

CONSUMPTION_ORDER: tuple[str, ...] = ("high", "mid_high", "mid", "mid_low", "low")

#: 未映射进规范键的 query 字段（会原样保留在 raw_metrics）
_AGE_KEYS = ("age",)
_SEX_KEYS = ("sex", "gender")
_CONSUMPTION_KEYS = ("consumption_level",)
_DINING_CONSUMPTION_KEYS = ("dining_consum_level", "dining_consumption_level")
_DINING_PREFERENCE_KEYS = ("dining_preference", "store_m_food", "poi_m_food", "store_m_shop")
_TGI_KEYS = ("tgi",)
_UV_KEYS = ("uv", "uv_index", "index")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def to_number(value: Any) -> Optional[float]:
    """尽量转 float；布尔 / 不可转换返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    if isinstance(value, Mapping):
        for key in ("uv", "value", "total", "index"):
            if key in value:
                got = to_number(value[key])
                if got is not None:
                    return got
    return None


def to_proportion(value: Any) -> Optional[float]:
    """把占比字符串 / 数字转成 0–1 的 float。"""
    number = to_number(value)
    if number is None:
        return None
    return round(number, 6)


def _ratio_dict(raw: Any, aliases: Optional[Mapping[str, str]] = None) -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            if str(key) in ("age", "sex", "uv", "value"):  # 兼容 {"age": {...}} 包裹
                nested = _ratio_dict(value, aliases)
                if nested:
                    out.update(nested)
                continue
            number = to_proportion(value)
            if number is None:
                continue
            key_text = str(key)
            if aliases is not None:
                key_text = aliases.get(key_text, aliases.get(key_text.lower(), key_text))
            out[key_text] = number
    elif isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, Mapping):
                name = item.get("item") or item.get("label") or item.get("name")
                number = to_proportion(item.get("value"))
                if name is None or number is None:
                    continue
                key_text = str(name)
                if aliases is not None:
                    key_text = aliases.get(key_text, aliases.get(key_text.lower(), key_text))
                out[key_text] = number
    return out


def ensure_demographic_keys(data: Mapping[str, Any] | None) -> dict[str, Any]:
    """补全 ``DEMOGRAPHIC_KEYS`` 声明的全部规范键（缺失的数值为 None，分布为空 dict）。"""
    out: dict[str, Any] = dict(data or {})
    for key in DEMOGRAPHIC_KEYS:
        if key not in out:
            out[key] = None if key in ("uv_index", "stats_type", "resident_ratio", "work_ratio") else {}
    return out


# ---------------------------------------------------------------------------
# 载荷解包
# ---------------------------------------------------------------------------


def unwrap_data(payload: Any) -> dict[str, Any]:
    """取云睿 MCP 返回的 ``data`` 段（若返回本身没有 data 则原样返回）。"""
    if not isinstance(payload, Mapping):
        return {}
    data = payload.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return dict(payload)


def charge_credits(payload: Any) -> Optional[float]:
    """读取本次调用计费积分（``data.chargeCnt``）；无则返回 None。"""
    data = unwrap_data(payload)
    return to_number(data.get("chargeCnt"))


def is_success_payload(payload: Any) -> bool:
    """判断返回是否为成功（兼容 ``code == 0`` 与高德 v3 ``status == "1"``）。"""
    if not isinstance(payload, Mapping):
        return False
    if "code" in payload:
        return str(payload.get("code")) in ("0", "200")
    if "status" in payload:
        return str(payload.get("status")) == "1"
    return True


def payload_message(payload: Any) -> str:
    if not isinstance(payload, Mapping):
        return ""
    return str(payload.get("message") or payload.get("info") or payload.get("detail") or "")


def extract_query(payload: Any) -> dict[str, Any]:
    """取洞察类工具的 ``data.query``。"""
    data = unwrap_data(payload)
    query = data.get("query")
    if isinstance(query, Mapping):
        return dict(query)
    return {}


# ---------------------------------------------------------------------------
# 客群 / 画像
# ---------------------------------------------------------------------------


def normalize_age_distribution(raw: Any) -> dict[str, float]:
    return _ratio_dict(raw)


def normalize_gender_distribution(raw: Any) -> dict[str, float]:
    out = _ratio_dict(raw, GENDER_ALIASES)
    # 统一补全 male / female（有的工具字段为 sex = {"女": .., "男": ..}）
    normalized: dict[str, float] = {}
    for key, value in out.items():
        normalized[key] = value
    if normalized:
        normalized.setdefault("male", 0.0)
        normalized.setdefault("female", 0.0)
    return normalized


def normalize_consumption_level(raw: Any) -> dict[str, float]:
    """消费水平分布 → ``{"high","mid_high","mid","mid_low","low"}``（缺失档补 0.0）。"""
    out = _ratio_dict(raw, CONSUMPTION_ALIASES)
    if not out:
        return {}
    normalized = {key: out.get(key, 0.0) for key in CONSUMPTION_ORDER}
    for key, value in out.items():  # 保留未知档位，避免丢数据
        normalized.setdefault(key, value)
    return normalized


def normalize_dining_consumption_level(raw: Any) -> dict[str, float]:
    """餐饮消费水平分布。

    工具真实返回是「价格段占比」（如 ``{"0-49": 0.55, "50-99": 0.39, ...}``），
    原样保留价格段键；若返回的是 高/中/低 档位，则按消费水平口径归一。
    """
    if isinstance(raw, Mapping):
        bands = {str(k): to_proportion(v) for k, v in raw.items()}
        if all(v is not None for v in bands.values()) and bands:
            if any(k in CONSUMPTION_ALIASES for k in bands):
                return normalize_consumption_level(raw)
            return {k: float(v) for k, v in bands.items() if v is not None}
    return _ratio_dict(raw)


def normalize_dining_preference(raw: Any) -> dict[str, float]:
    """餐饮偏好分布（品类 / 门店类型偏好占比）。"""
    return _ratio_dict(raw)


def normalize_tgi(raw: Any) -> dict[str, float]:
    """TGI（区域占比 ÷ 所在城市占比，1.0 为城市基准，**不是百分比**）。

    底层返回形如 ``[{"profile":"age","item":"19-24","label":"19–24岁","value":1.1695}]``，
    键归一为 ``"profile:item"``（如 ``age:19-24``）。
    """
    out: dict[str, float] = {}
    if raw is None:
        return out
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            number = to_number(value)
            if number is not None:
                out[str(key)] = number
        return out
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            number = to_number(item.get("value"))
            if number is None:
                continue
            profile = str(item.get("profile") or "").strip()
            key_part = str(item.get("item") or item.get("label") or "").strip()
            if not key_part:
                continue
            out[f"{profile}:{key_part}" if profile else key_part] = number
    return out


def normalize_demographics(
    query: Mapping[str, Any] | Any,
    *,
    stats_type: Optional[str] = None,
) -> dict[str, Any]:
    """把洞察类工具的 ``data.query`` 归一化为 ``DEMOGRAPHIC_KEYS`` 结构。"""
    raw_query: dict[str, Any] = dict(query) if isinstance(query, Mapping) else {}
    used: set[str] = set()

    uv_index: Optional[float] = None
    for key in _UV_KEYS:
        if key in raw_query:
            uv_index = to_number(raw_query.get(key))
            used.add(key)
            if uv_index is not None:
                break

    age: dict[str, float] = {}
    for key in _AGE_KEYS:
        if key in raw_query:
            age = normalize_age_distribution(raw_query.get(key))
            used.add(key)

    gender: dict[str, float] = {}
    for key in _SEX_KEYS:
        if key in raw_query:
            gender = normalize_gender_distribution(raw_query.get(key))
            used.add(key)

    consumption: dict[str, float] = {}
    for key in _CONSUMPTION_KEYS:
        if key in raw_query:
            consumption = normalize_consumption_level(raw_query.get(key))
            used.add(key)

    dining_consumption: dict[str, float] = {}
    for key in _DINING_CONSUMPTION_KEYS:
        if key in raw_query:
            dining_consumption = normalize_dining_consumption_level(raw_query.get(key))
            used.add(key)

    dining_preference: dict[str, float] = {}
    for key in _DINING_PREFERENCE_KEYS:
        if key in raw_query:
            dining_preference = normalize_dining_preference(raw_query.get(key))
            used.add(key)

    tgi: dict[str, float] = {}
    for key in _TGI_KEYS:
        if key in raw_query:
            tgi = normalize_tgi(raw_query.get(key))
            used.add(key)

    raw_metrics = {k: v for k, v in raw_query.items() if k not in used}

    out: dict[str, Any] = {
        "uv_index": uv_index,
        "stats_type": stats_type or str(raw_query.get("statsType") or "" or "home"),
        "age_distribution": age,
        "gender_distribution": gender,
        "consumption_level": consumption,
        "dining_consumption_level": dining_consumption,
        "dining_preference": dining_preference,
        "tgi": tgi,
        "raw_metrics": raw_metrics,
    }
    # 可选键：底层返回了才带上（不重复计入 raw_metrics）
    for optional_key in ("resident_ratio", "work_ratio"):
        if optional_key in raw_query:
            value = to_proportion(raw_query.get(optional_key))
            if value is not None:
                out[optional_key] = value
                out["raw_metrics"] = {k: val for k, val in out["raw_metrics"].items() if k != optional_key}
    return ensure_demographic_keys(out)


# ---------------------------------------------------------------------------
# 客流（日型 / 小时）
# ---------------------------------------------------------------------------


def normalize_daily_traffic(query: Mapping[str, Any] | Any) -> dict[str, float]:
    """月均天级客流指数归一化：``{"workday": 指数, "weekend": 指数, "holiday": 指数}``。

    ``query`` 既可以是洞察返回（取 ``uv``），也可以是 ``{"workday": ..}`` 形式的已命名字典。
    """
    if not isinstance(query, Mapping):
        return {}
    aliases = {
        "workday": "workday",
        "weekday": "workday",
        "工作日": "workday",
        "weekend": "weekend",
        "周末": "weekend",
        "holiday": "holiday",
        "节假日": "holiday",
        "allday": "allday",
        "整月": "allday",
    }
    out: dict[str, float] = {}
    if "uv" in query or "uv_index" in query:
        number = to_number(query.get("uv", query.get("uv_index")))
        if number is not None and "day_type" in query:
            key = aliases.get(str(query["day_type"]), str(query["day_type"]))
            out[key] = number
        return out
    for key, value in query.items():
        mapped = aliases.get(str(key), str(key))
        if mapped not in ("workday", "weekend", "holiday", "allday"):
            continue
        number = to_number(value)
        if number is not None:
            out[mapped] = number
    return out


def normalize_hourly_traffic(query: Mapping[str, Any] | Any) -> dict[str, float]:
    """月均小时级客流指数归一化：``{"17": 24951.0, "18": ...}``（键为小时字符串）。"""
    out: dict[str, float] = {}
    if not isinstance(query, Mapping):
        return out
    for key, value in query.items():
        key_text = str(key).strip()
        if not key_text.isdigit():
            continue
        hour = int(key_text)
        if not (0 <= hour <= 23):
            continue
        number = to_number(value)
        if number is None:
            continue
        out[str(hour)] = number
    return {k: out[k] for k in sorted(out, key=lambda h: int(h))}


# ---------------------------------------------------------------------------
# 点位（竞争供给）
# ---------------------------------------------------------------------------


def normalize_poi_count(payload: Any, *, codes: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """「点位数量－区域－月级」返回 → ``{"counts": {code: n}, "total": n, ...}``。"""
    data = unwrap_data(payload)
    raw = data.get("count")
    counts: dict[str, int] = {}
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes, Mapping)):
        for item in raw:
            if isinstance(item, Mapping):
                code = str(item.get("code", "") or "")
                total = to_number(item.get("total", item.get("count")))
                if total is not None:
                    counts[code] = int(total)
    elif isinstance(raw, Mapping):
        for code, total in raw.items():
            number = to_number(total)
            if number is not None:
                counts[str(code)] = int(number)
    elif to_number(raw) is not None:
        counts[""] = int(to_number(raw) or 0)
    code_list = list(codes or [])
    if code_list:
        counts = {code: counts.get(code, 0) for code in code_list}
    total = sum(counts.values())
    return {
        "counts": counts,
        "count": total,
        "queried_count": total,
        "charge_cnt": charge_credits(payload),
    }


_POI_FIELD_MAP: dict[str, str] = {
    "poi_name": "name",
    "poi_addr": "address",
    "poi_id": "poi_id",
    "brand_names": "brand",
    "brand_codes": "brand_code",
    "category_names": "type",
    "category_ids_6": "category_code",
    "category_ids_2": "category_code_2",
    "category_ids_4": "category_code_4",
    "lng_lat": "location",
    "adcode": "adcode",
}


def _poi_distance_m(location: Any, center: Optional[tuple[float, float]]) -> Optional[float]:
    if not center or not isinstance(location, str):
        return None
    parts = [p.strip() for p in location.split(",")]
    if len(parts) != 2:
        return None
    lon, lat = to_number(parts[0]), to_number(parts[1])
    if lon is None or lat is None:
        return None
    import math

    kx = 111.32 * math.cos(math.radians(center[1]))
    ky = 110.574
    dx = (lon - center[0]) * kx
    dy = (lat - center[1]) * ky
    return round(math.hypot(dx, dy) * 1000.0, 1)


def normalize_poi_items(
    payload: Any,
    *,
    limit: int = 200,
    center: Optional[tuple[float, float]] = None,
) -> dict[str, Any]:
    """「点位明细－区域－月级」返回 → 明细列表 + 是否截断（底层上限 200 条）。"""
    data = unwrap_data(payload)
    raw_info = data.get("info")
    rows: list[dict[str, Any]] = []
    if isinstance(raw_info, Mapping):
        for code, value in raw_info.items():
            if isinstance(value, Iterable) and not isinstance(value, (str, bytes, Mapping)):
                for item in value:
                    if isinstance(item, Mapping):
                        row = dict(item)
                        row.setdefault("category_code", str(code))
                        rows.append(row)
            elif isinstance(value, Mapping):
                row = dict(value)
                row.setdefault("category_code", str(code))
                rows.append(row)
    elif isinstance(raw_info, Iterable) and not isinstance(raw_info, (str, bytes)):
        rows = [dict(item) for item in raw_info if isinstance(item, Mapping)]

    normalized: list[dict[str, Any]] = []
    for row in rows:
        out: dict[str, Any] = {}
        for key, value in row.items():
            out[_POI_FIELD_MAP.get(key, key)] = value
        out.setdefault("name", str(out.get("poi_name") or ""))
        out.setdefault("brand", str(out.get("brand") or ""))
        out.setdefault("address", str(out.get("address") or ""))
        out.setdefault("type", str(out.get("type") or ""))
        if "distance_m" not in out:
            distance = _poi_distance_m(out.get("location"), center)
            if distance is not None:
                out["distance_m"] = distance
        normalized.append(out)

    truncated = len(normalized) > limit
    return {
        "items": normalized[:limit],
        "items_truncated": truncated,
        "queried_count": len(normalized),
        "charge_cnt": charge_credits(payload),
    }


def normalize_place_text(payload: Any) -> list[dict[str, Any]]:
    """高德 v3 POI 关键字搜索（``amap_v3_place_text``）返回 → 候选点原始条目。"""
    if not isinstance(payload, Mapping):
        return []
    pois = payload.get("pois")
    out: list[dict[str, Any]] = []
    if isinstance(pois, Iterable) and not isinstance(pois, (str, bytes, Mapping)):
        for poi in pois:
            if isinstance(poi, Mapping):
                out.append(dict(poi))
    return out


# ---------------------------------------------------------------------------
# 可达圈
# ---------------------------------------------------------------------------


def normalize_reach_walk(payload: Any, *, minutes: int = 10) -> dict[str, Any]:
    """步行可达圈返回 → ``{"minutes": n, "area_km2": x, "wkt": ..., "pending": bool}``。"""
    data = unwrap_data(payload)
    index_data = data.get("indexData") if isinstance(data.get("indexData"), Mapping) else {}
    query = (index_data or {}).get("query") if isinstance(index_data, Mapping) else None
    if not isinstance(query, Mapping):
        query = data.get("query") if isinstance(data.get("query"), Mapping) else {}
    area = to_number(query.get("area"))
    notice = query.get("notice") if isinstance(query, Mapping) else None
    pending = area is None and bool(notice)
    return {
        "minutes": int(minutes),
        "area_km2": area,
        "wkt": query.get("wkt") if isinstance(query, Mapping) else None,
        "pending": pending,
        "notice": str(notice) if notice else "",
    }


def normalize_reach_drive_ride(payload: Any) -> dict[str, Any]:
    """驾车 / 骑行可达圈返回 → ``{"area_km2": x, "wkt": ...}``。"""
    data = unwrap_data(payload)
    return {
        "area_km2": to_number(data.get("area")),
        "wkt": data.get("wkt"),
    }


# ---------------------------------------------------------------------------
# 组合块
# ---------------------------------------------------------------------------


def build_competition_block(
    *,
    category_code: str = "",
    category_name: str = "",
    radius_m: Optional[float] = None,
    count: int = 0,
    queried_count: Optional[int] = None,
    items: Optional[list[dict[str, Any]]] = None,
    items_truncated: bool = False,
) -> dict[str, Any]:
    """按 ``COMPETITION_KEYS`` 组装竞争块；缺密度时按圆面积估算。"""
    import math

    density: Optional[float] = None
    if radius_m and radius_m > 0:
        area_km2 = math.pi * (float(radius_m) / 1000.0) ** 2
        if area_km2 > 0:
            density = round(count / area_km2, 2)
    return {
        "category_code": category_code,
        "category_name": category_name,
        "radius_m": float(radius_m) if radius_m else None,
        "count": int(count),
        "density_per_km2": density,
        "items": list(items or []),
        "items_truncated": bool(items_truncated),
        "queried_count": int(queried_count) if queried_count is not None else int(count),
    }


def build_reach_block(
    *,
    walk: Optional[dict[int | str, float]] = None,
    bike: Optional[dict[int | str, float]] = None,
    drive: Optional[dict[int | str, float]] = None,
) -> dict[str, Any]:
    """按契约组装 ``reach`` 块（面积为 km²，分钟键为字符串）。"""

    def _clean(block: Optional[dict[int | str, float]]) -> dict[str, float]:
        out: dict[str, float] = {}
        for key, value in (block or {}).items():
            number = to_number(value)
            if number is None:
                continue
            out[str(key)] = number
        return {k: out[k] for k in sorted(out, key=lambda m: float(m))}

    reach: dict[str, Any] = {}
    walk_clean, bike_clean, drive_clean = _clean(walk), _clean(bike), _clean(drive)
    if walk_clean:
        reach["walk"] = walk_clean
    if bike_clean:
        reach["bike"] = bike_clean
    if drive_clean:
        reach["drive"] = drive_clean
    if walk_clean:
        first_key = sorted(walk_clean, key=lambda m: float(m))[0]
        reach["summary"] = {
            "walk_area_km2": walk_clean[first_key],
            "walk_minutes": int(float(first_key)),
        }
    return reach
