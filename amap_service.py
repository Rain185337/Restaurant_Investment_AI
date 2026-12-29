"""高德 REST API 辅助封装（T2）：地址 → 经纬度 + 周边 POI 检索（分页 / 半径 / 分类统计）。

用途：云睿 MCP 能力不提供地理编码与「商圈名 → 坐标」解析，本模块用高德 REST（``AMAP_API_KEY``）
补齐输入解析层；没有 Key 时给出友好中文提示，并允许手工填写经纬度或直接选内置示例点
（``ria.location.MockLocationProvider.resolve_sites``）。

相对旧实现（T2 改造点）：
1. ``AMAP_API_KEY`` 改为**调用时读取**（不在 import 时固化），缺失时抛中文 ``RiaUnavailableError``；
2. ``search_nearby_poi`` 支持**分页**（旧实现固定 ``page=1, offset=25``，最多 25 条）；
   默认最多 4 页（100 条），可用 ``max_pages`` 调到高德上限 100 页；单页固定 25 条（高德限制）；
3. 新增半径校验（1–50000 米）、返回字段补充（``poi_id`` / ``typecode`` / ``adcode`` / 经纬度数值），
   新增 ``poi_category_stats`` 分类统计（按 2 / 4 / 6 位分类码聚合计数）；
4. 旧返回键 ``name/type/address/location/distance`` 保持不变，向后兼容。

能力边界（高德 Web 服务 API 限制）：
- ``place/around`` 单页最多 25 条、最多翻 100 页（约 2500 条）；超出部分无法通过该接口取得；
- 周边搜索半径上限 50000 米；关键词只支持单个；
- 需要真实网络与有效的 ``AMAP_API_KEY``；本模块**不用于**单元测试（测试一律 monkeypatch）。

⚠️ 本模块不打印、不记录 API Key；错误消息里也不会出现 key 或带凭证的 URL。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional, Sequence

from ria.contracts import RiaUnavailableError, RiaValidationError

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

BASE_URL = "https://restapi.amap.com/v3"
DEFAULT_TIMEOUT = 15.0
PAGE_SIZE = 25  # 高德 place/around 单页上限（不可超过 25）
MAX_PAGES = 100  # 高德 place/around 最大页数
DEFAULT_MAX_PAGES = 4  # 默认 4 页 = 100 条，避免一次拉太多
DEFAULT_RADIUS_M = 1000
MIN_RADIUS_M = 1
MAX_RADIUS_M = 50000

_NO_KEY_MESSAGE = (
    "未配置高德 REST API Key（AMAP_API_KEY），无法在线解析地址。"
    "你可以：① 手工填写点位经纬度；② 直接选择内置示例候选点（LOCATION_PROVIDER=mock），"
    "或在 .env 中补齐 AMAP_API_KEY 后重试。"
)


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv  # 局部导入，避免 import 本模块就改环境变量
    except ImportError:  # pragma: no cover
        return
    load_dotenv(override=False)


def api_key() -> str:
    """调用时读取 ``AMAP_API_KEY``（环境变量优先，其次 .env）。"""
    import os

    key = (os.getenv("AMAP_API_KEY") or "").strip()
    if key:
        return key
    _load_dotenv_if_available()
    return (os.getenv("AMAP_API_KEY") or "").strip()


def is_configured() -> bool:
    """是否已配置高德 REST Key。"""
    return bool(api_key())


def _require_key() -> str:
    key = api_key()
    if not key:
        raise RiaUnavailableError(_NO_KEY_MESSAGE)
    return key


def _request_json(url: str, params: Mapping[str, Any], *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """执行一次高德 REST 请求（测试可 monkeypatch 本函数，无需真实网络）。

    注意：错误消息只包含高德返回的 ``info`` / 状态，不包含 key 与完整 URL。
    """
    if requests is None:  # pragma: no cover
        raise RiaUnavailableError("缺少 requests 依赖，无法调用高德 REST 接口；请改用内置示例点")
    try:
        response = requests.get(url, params=dict(params), timeout=timeout)
    except requests.Timeout as exc:  # type: ignore[union-attr]
        raise RiaUnavailableError(f"高德 REST 接口超时（>{timeout:.0f} 秒），请稍后重试或改用内置示例点") from exc
    except requests.RequestException as exc:  # type: ignore[union-attr]
        raise RiaUnavailableError(
            f"高德 REST 接口网络不可用：{type(exc).__name__}；请检查网络或改用内置示例点"
        ) from exc
    status = getattr(response, "status_code", 200)
    if status in (401, 403):
        raise RiaUnavailableError(f"高德 REST 接口鉴权失败（HTTP {status}）：请检查 .env 中的 AMAP_API_KEY")
    if status >= 400:
        raise RiaUnavailableError(f"高德 REST 接口返回异常状态码 HTTP {status}；请稍后重试")
    try:
        data = response.json()
    except ValueError as exc:
        raise RiaUnavailableError("高德 REST 接口返回了非 JSON 响应，协议不匹配") from exc
    if not isinstance(data, Mapping):
        raise RiaUnavailableError("高德 REST 接口返回了非对象 JSON 响应，协议不匹配")
    return dict(data)


def _validate_lon_lat(longitude: Any, latitude: Any) -> tuple[float, float]:
    try:
        lon = float(longitude)
        lat = float(latitude)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"经纬度必须是数字：经度 {longitude!r}、纬度 {latitude!r}") from exc
    if not (-180.0 <= lon <= 180.0):
        raise RiaValidationError(f"经度超出合法范围（-180~180）：{longitude!r}")
    if not (-90.0 <= lat <= 90.0):
        raise RiaValidationError(f"纬度超出合法范围（-90~90）：{latitude!r}")
    return lon, lat


def validate_radius(radius_m: Any) -> int:
    """校验周边搜索半径（米）：1–50000。"""
    try:
        value = int(float(radius_m))
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"搜索半径必须是数字（米）：{radius_m!r}") from exc
    if value < MIN_RADIUS_M or value > MAX_RADIUS_M:
        raise RiaValidationError(
            f"搜索半径超出合法范围：{value} 米，允许 {MIN_RADIUS_M}–{MAX_RADIUS_M} 米"
        )
    return value


def geocode_address(address: str, city: Optional[str] = None) -> dict[str, Any]:
    """地址 → 经纬度（高德 geocode/geo）。

    返回键：``longitude`` / ``latitude`` / ``formatted_address`` / ``adcode`` /
    ``city`` / ``district`` / ``level``（后 4 项为新字段，旧键保持不变）。
    """
    text = (address or "").strip()
    if not text:
        raise RiaValidationError("地址不能为空：请输入城市 + 商圈 / 街道 / 地标名称")
    key = _require_key()
    params: dict[str, Any] = {"key": key, "address": text, "output": "JSON"}
    if city:
        params["city"] = str(city).strip()
    data = _request_json(f"{BASE_URL}/geocode/geo", params)
    if str(data.get("status")) != "1" or not data.get("geocodes"):
        info = data.get("info") or "未知错误"
        raise RiaUnavailableError(
            f"地址解析失败：{info}（{text!r}）；请补充城市 / 更具体的门牌或地标，或手工填写经纬度"
        )
    first = data["geocodes"][0]
    location = str(first.get("location") or "")
    try:
        lon_text, lat_text = location.split(",")
        longitude, latitude = float(lon_text), float(lat_text)
    except ValueError as exc:
        raise RiaUnavailableError(f"地址解析返回的坐标格式异常：{location!r}") from exc
    return {
        "longitude": longitude,
        "latitude": latitude,
        "formatted_address": first.get("formatted_address", ""),
        "adcode": first.get("adcode", ""),
        "city": first.get("city", "") or city or "",
        "district": first.get("district", ""),
        "level": first.get("level", ""),
    }


def regeocode(longitude: float, latitude: float, radius: int = 1000) -> dict[str, Any]:
    """坐标 → 地址（高德 geocode/regeo）。"""
    lon, lat = _validate_lon_lat(longitude, latitude)
    radius_value = validate_radius(radius)
    key = _require_key()
    params = {
        "key": key,
        "location": f"{lon},{lat}",
        "radius": radius_value,
        "extensions": "base",
        "output": "JSON",
    }
    data = _request_json(f"{BASE_URL}/geocode/regeo", params)
    if str(data.get("status")) != "1" or not isinstance(data.get("regeocode"), Mapping):
        info = data.get("info") or "未知错误"
        raise RiaUnavailableError(f"逆地理编码失败：{info}")
    regeo = data["regeocode"]
    component = regeo.get("addressComponent") if isinstance(regeo.get("addressComponent"), Mapping) else {}
    return {
        "formatted_address": regeo.get("formatted_address", ""),
        "adcode": component.get("adcode", ""),
        "city": component.get("city", ""),
        "district": component.get("district", ""),
        "township": component.get("township", ""),
    }


def _normalize_poi(poi: Mapping[str, Any]) -> dict[str, Any]:
    location = str(poi.get("location") or "")
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    if "," in location:
        try:
            lon_text, lat_text = location.split(",", 1)
            longitude, latitude = float(lon_text), float(lat_text)
        except ValueError:
            longitude = latitude = None
    distance_raw = poi.get("distance")
    distance_m: Optional[float] = None
    try:
        if distance_raw not in (None, "", []):
            distance_m = float(distance_raw)
    except (TypeError, ValueError):
        distance_m = None
    biz_ext = poi.get("biz_ext") if isinstance(poi.get("biz_ext"), Mapping) else {}
    return {
        # 旧键（保持兼容）
        "name": poi.get("name"),
        "type": poi.get("type"),
        "address": poi.get("address"),
        "location": location,
        "distance": distance_raw,
        # 新增键
        "poi_id": poi.get("id"),
        "typecode": str(poi.get("typecode") or ""),
        "distance_m": distance_m,
        "longitude": longitude,
        "latitude": latitude,
        "adcode": poi.get("adcode"),
        "pname": poi.get("pname"),
        "cityname": poi.get("cityname"),
        "adname": poi.get("adname"),
        "rating": biz_ext.get("rating") if isinstance(biz_ext, Mapping) else None,
    }


def search_nearby_poi(
    longitude: float,
    latitude: float,
    keyword: str = "餐饮",
    radius: int = DEFAULT_RADIUS_M,
    *,
    max_pages: Optional[int] = None,
    types: Optional[str] = None,
    sortrule: str = "distance",
) -> list[dict[str, Any]]:
    """周边 POI 搜索（高德 place/around）。

    - **分页**：单页 25 条；``max_pages`` 缺省 4 页（最多 100 条），上限 100 页（高德限制）；
      当某页返回条数 < 25 时视为最后一页并提前结束；
    - 半径：1–50000 米（默认 1000）；
    - ``keyword`` 缺省「餐饮」；``types`` 可传高德分类码（如 ``050300``）做分类过滤；
    - 返回条目包含旧键 ``name/type/address/location/distance`` 及新增结构化字段。
    """
    lon, lat = _validate_lon_lat(longitude, latitude)
    radius_value = validate_radius(radius)
    text = (keyword or "").strip()
    if not text and not types:
        raise RiaValidationError("周边搜索必须提供关键词或分类代码（types）")
    pages = DEFAULT_MAX_PAGES if max_pages is None else int(max_pages)
    if pages < 1:
        raise RiaValidationError(f"max_pages 必须 ≥ 1，收到 {pages}")
    if pages > MAX_PAGES:
        raise RiaValidationError(f"max_pages 不能超过 {MAX_PAGES}（高德单接口最多翻 {MAX_PAGES} 页）")

    key = _require_key()
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    url = f"{BASE_URL}/place/around"
    for page in range(1, pages + 1):
        params: dict[str, Any] = {
            "key": key,
            "location": f"{lon},{lat}",
            "radius": radius_value,
            "offset": PAGE_SIZE,
            "page": page,
            "sortrule": sortrule,
            "extensions": "base",
            "output": "JSON",
        }
        if text:
            params["keywords"] = text
        if types:
            params["types"] = types
        data = _request_json(url, params)
        if str(data.get("status")) != "1":
            info = data.get("info") or "未知错误"
            raise RiaUnavailableError(f"周边 POI 搜索失败：{info}（第 {page} 页）")
        pois = data.get("pois")
        if not isinstance(pois, Iterable) or isinstance(pois, (str, bytes, Mapping)):
            break
        page_items = list(pois)
        for poi in page_items:
            if not isinstance(poi, Mapping):
                continue
            normalized = _normalize_poi(poi)
            dedupe_key = str(normalized.get("poi_id") or normalized.get("name") or "")
            if dedupe_key and dedupe_key in seen:
                continue
            if dedupe_key:
                seen.add(dedupe_key)
            results.append(normalized)
        if len(page_items) < PAGE_SIZE:
            break
    return results


def poi_category_stats(pois: Sequence[Mapping[str, Any]], *, level: int = 6) -> list[dict[str, Any]]:
    """按分类码聚合 POI 数量（``level`` ∈ {2, 4, 6}，对应高德类目层级）。

    返回 ``[{"code": "050300", "name": "快餐厅", "count": 12}, ...]``（按数量降序）。
    """
    if level not in (2, 4, 6):
        raise RiaValidationError(f"分类层级非法：{level!r}，可选 2 / 4 / 6")
    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    for poi in pois:
        if not isinstance(poi, Mapping):
            continue
        typecode = str(poi.get("typecode") or "").strip()
        type_text = str(poi.get("type") or "")
        parts = [p.strip() for p in type_text.split(";") if p.strip()]
        if typecode.isdigit() and len(typecode) >= level:
            code = typecode[:level]
        elif parts:
            # 高德 type 为「大类;中类;小类」，按层级映射
            index = {2: 0, 4: 1, 6: 2}[level]
            code = parts[min(index, len(parts) - 1)]
        else:
            continue
        counts[code] = counts.get(code, 0) + 1
        if code not in names:
            names[code] = parts[min({2: 0, 4: 1, 6: 2}[level], len(parts) - 1)] if parts else ""
    stats = [{"code": code, "name": names.get(code, ""), "count": count} for code, count in counts.items()]
    stats.sort(key=lambda item: (-item["count"], item["code"]))
    return stats


def example_points() -> list[dict[str, Any]]:
    """内置示例点（没有 AMAP_API_KEY 时的兜底，来自 ria/location/fixtures/*.json）。"""
    from ria.location.fixtures import load_all_fixtures

    points: list[dict[str, Any]] = []
    for fx in load_all_fixtures():
        site = fx.get("site") or {}
        points.append(
            {
                "id": site.get("id"),
                "name": site.get("name"),
                "type": site.get("type"),
                "address": site.get("address"),
                "longitude": site.get("longitude"),
                "latitude": site.get("latitude"),
                "city": site.get("city"),
                "business_district": site.get("business_district"),
                "is_mock": True,
                "note": "内置示例点（示例数据，非真实门店）",
            }
        )
    return points
