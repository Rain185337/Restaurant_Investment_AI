"""位置数据 Provider 实现（T2）。

对外冻结入口（见 ``docs/notes/T0.md`` 第 2 节）::

    from ria.location import get_provider, LocationProvider
    provider = get_provider()                            # 读 LOCATION_PROVIDER，缺省 mock
    sites = provider.resolve_sites("成都春熙路", city="成都")
    snapshot = provider.fetch_snapshot(sites[0], month="202609")

MVP 9 项云睿 MCP 能力按作用域抽象为 3 组方法（两个 Provider 都提供）：

1) 常驻分析 / 客流分析（客群画像 + 日型 + 时段）
   - ``demographics_profile(site, month, stats_type, profiles, tgi, poi_detail)``
   - ``traffic_daily(site, month, day_type, profiles)``
   - ``traffic_hourly(site, month, hours, day_type)``
2) 点位（竞争供给）
   - ``competition(site, month, code, radius_m, with_detail, fields)``
3) 可达圈
   - ``reach(site, minutes, mode)``

``fetch_snapshot`` 把上述三组能力编排成 ``SiteSnapshot``（含 ``sources`` / ``raw`` / ``warnings``）。
所有能力方法都做参数前置校验（``ria.location.validation``），越界报中文 ``RiaValidationError``。

模式与网络边界：
- ``MockLocationProvider``（默认）只读 ``ria/location/fixtures/*.json``，**绝不访问网络**；
- ``McpLocationProvider`` 只在 ``LOCATION_PROVIDER=mcp``（或显式 ``get_provider("mcp")``）时启用，
  且 ``RIA_REAL_MCP=0`` 可硬关闭；凭证缺失/网络不可用/鉴权失败都给中文 ``RiaUnavailableError``；
- 缓存与额度保护由 :class:`ria.location.cache.CachingLocationProvider` 包装（默认开启）。
"""
from __future__ import annotations

import copy
import functools
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Protocol, Sequence, runtime_checkable

from ria.contracts import (
    RiaNotFoundError,
    RiaUnavailableError,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    now_iso,
)
from ria.location import fixtures as fixture_loader
from ria.location import normalize as nz
from ria.location import validation as v
from ria.location.cache import CachingLocationProvider, LocationStore
from ria.location.codes import code_summary, resolve_codes
from ria.location.mcp_client import McpClient
from ria.location.registry import capability
from ria.location.results import CapabilityResult

# ---- 工具名（来自 2026-12-29 tools/list 真实返回；见 ria/location/tool_registry.json）----
TOOL_RESIDENT_AOI = "amap_gapi_month_aoi_pmnt_insight"
TOOL_RESIDENT_FENCE = "amap_gapi_month_wkt_pmnt_insight"
TOOL_FLOW_AOI_DAILY = "amap_gapi_month_aoi_flow_insight"
TOOL_FLOW_AOI_HOURLY = "amap_gapi_month_hour_aoi_flow_insight"
TOOL_FLOW_FENCE_DAILY = "amap_gapi_month_wkt_flow_insight"
TOOL_FLOW_FENCE_HOURLY = "amap_gapi_month_hour_wkt_flow_insight"
TOOL_POI_COUNT = "amap_gapi_poi_query_category_brand_cnt"
TOOL_POI_DETAIL = "amap_gapi_poi_query_category_brand_info"
TOOL_REACH_WALK = "amap_gapi_site_reachable_walk"
TOOL_REACH_DRIVE_RIDE = "amap_gapi_site_reachable_drive_ride"
TOOL_PLACE_TEXT = "amap_v3_place_text"
TOOL_FLOW_ADCODE_DAILY = "amap_gapi_month_adcode_flow_insight"

# ---- 默认口径 ----
DEFAULT_STATS_TYPE = "home"
DEFAULT_COMPETITION_CODE = "050300"  # 快餐厅（2026-12-29 只读探测实测代码，见 config/location_codes.yaml）
DEFAULT_DAY_TYPES: tuple[tuple[str, str], ...] = (
    ("weekday", "workday"),
    ("weekend", "weekend"),
    ("holiday", "holiday"),
)
# P0-2：代表性早/午/下午茶/晚/夜宵时段（云睿小时接口支持逗号拼接多小时，单次调用不增加积分）
DEFAULT_HOURS: tuple[int, ...] = (8, 9, 11, 12, 14, 15, 17, 18, 19, 20, 21)
DEFAULT_REACH_MINUTES = 10
REACH_MODES: tuple[str, ...] = ("walk", "bike", "drive")
MAX_CANDIDATES = 5

REAL_MCP_ENV = "RIA_REAL_MCP"
# P0-1：同行政区基准（district_relative）默认关闭，避免额外消耗行政区客流 MCP 积分
DISTRICT_BASELINE_ENV = "RIA_LOCATION_DISTRICT_BASELINE"
INDEX_IS_NOT_PEOPLE_NOTE = "所有「指数」均为相对指数，不是人数；月级 / 月均天级 / 月均小时级数据非实时"

_CIRCLE_WKT_RE = re.compile(
    r"^CIRCLE\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)$",
    re.IGNORECASE,
)


@runtime_checkable
class LocationProvider(Protocol):
    """位置数据提供方统一协议：页面与上层只依赖本协议。"""

    name: str
    is_mock: bool

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        """把地址/商圈/候选点描述解析为候选点位列表。"""
        ...

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        """取点位月级快照（客群/日型客流/小时客流/竞争/可达圈）。"""
        ...


# ===========================================================================
# 公共站点几何 / 来源工具
# ===========================================================================


def _parse_circle_wkt(text: str) -> Optional[tuple[float, float, float]]:
    match = _CIRCLE_WKT_RE.match((text or "").strip())
    if not match:
        return None
    return float(match.group(1)), float(match.group(2)), float(match.group(3))


def site_geometry(site: SiteSpec) -> dict[str, Any]:
    """解析站点几何：优先 aoiId → 多边形 wkt → CIRCLE wkt → 经纬度 + 半径。"""
    if site.aoi_id:
        return {"kind": "aoi", "aoi_id": str(site.aoi_id)}
    wkt = (site.wkt or "").strip()
    circle = _parse_circle_wkt(wkt)
    if circle is not None:
        lon, lat, radius_m = circle
        return {
            "kind": "circle",
            "longitude": v.validate_longitude(lon),
            "latitude": v.validate_latitude(lat),
            "radius_m": radius_m,
        }
    if wkt:
        return {"kind": "wkt", "wkt": wkt}
    if site.longitude is not None and site.latitude is not None:
        return {
            "kind": "circle",
            "longitude": v.validate_longitude(site.longitude),
            "latitude": v.validate_latitude(site.latitude),
            "radius_m": float(site.radius_m) if site.radius_m else 1000.0,
        }
    if site.adcode and not site.longitude and not site.latitude:
        return {"kind": "adcode", "adcode": str(site.adcode)}
    raise RiaValidationError(
        "点位缺少可用于位置查询的几何信息：请填写经纬度、围栏坐标串（wkt）或选择内置示例点"
    )


def _site_center(site: SiteSpec) -> tuple[float, float]:
    geometry = site_geometry(site)
    if geometry["kind"] == "circle":
        return geometry["longitude"], geometry["latitude"]
    raise RiaValidationError("该能力需要点位中心点经纬度（圆形围栏 / 经纬度点位），请检查点位定义")


def _capability_label(tool: str) -> str:
    meta = capability(tool)
    return meta["name"] if meta else tool


def _dedupe(items: Iterable[str]) -> list[str]:
    """保序去重（多条能力可能给出相同的口径提示）。"""
    seen: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return seen


def _track_charge(method):
    """修饰 McpLocationProvider 的公开方法：进入时开一层积分统计，退出时写回 ``last_charge_cnt``。

    每层 frame 只统计本层自己的工具调用；``fetch_snapshot`` 这类外层方法会同时累加内层
    （``demographics_profile`` / ``traffic_daily`` / ``traffic_hourly`` / ``competition`` / ``reach``）
    的所有 ``chargeCnt``，嵌套调用不会清零外层累计。
    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        self._charge_begin()
        try:
            return method(self, *args, **kwargs)
        finally:
            self._charge_end()

    return wrapper


def _district_baseline_enabled() -> bool:
    """是否附带行政区基准（默认关闭；仅显式 RIA_LOCATION_DISTRICT_BASELINE=1/true 时开启）。"""
    flag = (os.getenv(DISTRICT_BASELINE_ENV) or "").strip().lower()
    return flag in ("1", "true", "yes", "on", "y", "是", "开启")


def _reach_modes_from_env() -> tuple[str, ...]:
    raw = (os.getenv("RIA_LOCATION_REACH_MODES") or "walk").strip().lower()
    modes = [m.strip() for m in raw.split(",") if m.strip()]
    valid = tuple(m for m in modes if m in REACH_MODES)
    return valid or ("walk",)


# ===========================================================================
# Provider 基类：3 组能力 + fetch_snapshot 编排
# ===========================================================================


class BaseLocationProvider:
    """两个 Provider 的公共骨架：参数校验 + ``fetch_snapshot`` 编排。

    子类只需实现 5 个能力方法与 ``resolve_sites``。
    """

    name: str = "base"
    is_mock: bool = False

    # ---- 子类实现的能力方法 ----
    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:  # pragma: no cover
        raise NotImplementedError

    def demographics_profile(
        self,
        site: SiteSpec,
        month: str,
        *,
        stats_type: str = DEFAULT_STATS_TYPE,
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:  # pragma: no cover
        raise NotImplementedError

    def traffic_daily(
        self,
        site: SiteSpec,
        month: str,
        *,
        day_type: str = "weekend",
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:  # pragma: no cover
        raise NotImplementedError

    def traffic_hourly(
        self,
        site: SiteSpec,
        month: str,
        *,
        hours: Optional[Sequence[int]] = None,
        day_type: str = "weekend",
    ) -> CapabilityResult:  # pragma: no cover
        raise NotImplementedError

    def competition(
        self,
        site: SiteSpec,
        month: str,
        *,
        code: Optional[str] = None,
        radius_m: Optional[float] = None,
        with_detail: bool = False,
        fields: Optional[Sequence[str]] = None,
    ) -> CapabilityResult:  # pragma: no cover
        raise NotImplementedError

    def reach(
        self,
        site: SiteSpec,
        *,
        minutes: int = DEFAULT_REACH_MINUTES,
        mode: str = "walk",
    ) -> CapabilityResult:  # pragma: no cover
        raise NotImplementedError

    def district_traffic_baseline(self, adcode: str, month: str) -> dict[str, Any]:  # pragma: no cover
        """可选扩展：同行政区月级客流基准（district_relative 校准用）。

        返回 ``{"index": float, "month": "YYYYMM", "adcode": str, "source": SourceRef-dict, "note": str}``。
        默认只在 ``RIA_LOCATION_DISTRICT_BASELINE=1`` 或显式调用时触发（真实模式会增加 1 次行政区查询）。
        """
        raise NotImplementedError

    def snapshot_reach_modes(self) -> tuple[str, ...]:
        """当前 fetch_snapshot 实际请求的可达圈模式（供缓存键区分 walk vs walk+bike 等）。"""
        modes = list(_reach_modes_from_env())
        if self.is_mock and "bike" not in modes:
            modes.append("bike")
        return tuple(dict.fromkeys(modes))

    # ---- 编排：一次取齐快照 ----
    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        """取点位月级快照：常驻客群 + 三档日型客流 + 小时客流 + 竞争 + 可达圈。"""
        month = v.validate_month(month)
        warnings: list[str] = [INDEX_IS_NOT_PEOPLE_NOTE]
        sources: list[SourceRef] = []
        raw: dict[str, Any] = {}

        if bool(site.is_mock) != bool(self.is_mock):
            warnings.append(
                "点位定义来自示例候选点，而数据来自 "
                + ("真实 MCP" if not self.is_mock else "内置示例夹具")
                + "；请以快照的 is_mock 标记为准"
            )

        # 1) 常驻分析（客群画像）
        res_demo = self.demographics_profile(
            site, month, stats_type=DEFAULT_STATS_TYPE, profiles=list(v.DEFAULT_PROFILES)
        )
        demographics = res_demo.value
        sources.extend(res_demo.sources)
        raw.update(res_demo.raw)
        warnings.extend(res_demo.warnings)

        # 2) 客流分析：月均天级（工作日 / 周末 / 节假日）+ 月均小时级（周末）
        daily_traffic: dict[str, float] = {}
        visitor_profile: dict[str, Any] = {}
        for day_type, key in DEFAULT_DAY_TYPES:
            profiles = list(v.DEFAULT_PROFILES) if day_type == "weekend" else ["uv"]
            res_day = self.traffic_daily(site, month, day_type=day_type, profiles=profiles)
            uv = nz.to_number(res_day.value.get("uv_index"))
            if uv is not None:
                daily_traffic[key] = float(uv)
            if day_type == "weekend":
                visitor_profile = dict(res_day.value)
            sources.extend(res_day.sources)
            raw.update(res_day.raw)
            warnings.extend(res_day.warnings)

        res_hour = self.traffic_hourly(site, month, hours=list(DEFAULT_HOURS), day_type="weekend")
        hourly_traffic = dict(res_hour.value)
        sources.extend(res_hour.sources)
        raw.update(res_hour.raw)
        warnings.extend(res_hour.warnings)

        # 3) 点位（竞争供给）
        category_code = str(site.extra.get("category_code") or DEFAULT_COMPETITION_CODE)
        poi_radius_m, clamp_warnings = self._poi_radius_m(site)
        warnings.extend(clamp_warnings)
        res_comp = self.competition(site, month, code=category_code, radius_m=poi_radius_m)
        competition = res_comp.value
        sources.extend(res_comp.sources)
        raw.update(res_comp.raw)
        warnings.extend(res_comp.warnings)

        # 4) 可达圈（默认只查步行，可用 RIA_LOCATION_REACH_MODES=walk,bike,drive 扩展）
        #   P1-1：mock 示例夹具自带 reach.bike，离线模式默认一并返回骑行可达圈（零网络/零积分）；
        #   真实 MCP 仍仅在 RIA_LOCATION_REACH_MODES 包含 bike 时查询，不强制增加 MCP 调用。
        reach_block: dict[str, Any] = {}
        reach_modes = list(self.snapshot_reach_modes())
        for mode in reach_modes:
            try:
                res_reach = self.reach(site, minutes=DEFAULT_REACH_MINUTES, mode=mode)
            except RiaUnavailableError as exc:
                warnings.append(f"{mode} 可达圈获取失败，已跳过：{exc}")
                continue
            minutes_key = str(res_reach.value.get("minutes", DEFAULT_REACH_MINUTES))
            area = nz.to_number(res_reach.value.get("area_km2"))
            if area is not None:
                reach_block.setdefault(mode, {})[minutes_key] = float(area)
            sources.extend(res_reach.sources)
            raw.update(res_reach.raw)
            warnings.extend(res_reach.warnings)
        if reach_block.get("walk"):
            first_key = sorted(reach_block["walk"], key=lambda m: float(m))[0]
            reach_block["summary"] = {
                "walk_area_km2": reach_block["walk"][first_key],
                "walk_minutes": int(float(first_key)),
            }

        snapshot_extra: dict[str, Any] = {
            "provider": self.name,
            "index_note": "指数为相对指数，不是人数；月均数据非实时",
        }
        # P0-1 可选增强：仅在显式开启且点位有 adcode 时附带同行政区月级客流基准（默认关闭，不额外耗积分）
        # 真实模式下行政区接口仅返回整区原始 UV（无面积密度口径），对围栏点位（per_km2）必然触发
        # scope_mismatch 被跳过，因此前置跳过以避免无效消耗 MCP 积分。
        if _district_baseline_enabled() and site.adcode:
            geom_kind = site_geometry(site).get("kind")
            if not self.is_mock and geom_kind in ("circle", "wkt"):
                warnings.append(
                    "真实 MCP 行政区客流基准缺少面积密度口径，已跳过对围栏点位的行政区查询"
                    "（避免无效消耗积分）；多点位横向对比请使用 estimate_batch（peer_relative）或提供参考店"
                )
            else:
                try:
                    baseline = self.district_traffic_baseline(str(site.adcode), month)
                    if isinstance(baseline, Mapping) and baseline.get("index"):
                        snapshot_extra["district_baseline"] = dict(baseline)
                    else:
                        warnings.append("行政区基准未返回有效指数，district_relative 校准不可用")
                except Exception as exc:  # noqa: BLE001 —— 可选增强失败不影响快照主流程
                    warnings.append(f"行政区基准获取失败（可选增强，已跳过）：{exc}")

        return SiteSnapshot(
            site=site,
            demographics=demographics,
            visitor_profile=visitor_profile,
            daily_traffic=daily_traffic,
            hourly_traffic=hourly_traffic,
            competition=competition,
            reach=reach_block,
            sources=sources,
            raw=raw,
            is_mock=bool(self.is_mock),
            month=month,
            warnings=_dedupe(warnings),
            extra=snapshot_extra,
        )

    # ---- 公共辅助 ----
    def _poi_radius_m(self, site: SiteSpec) -> tuple[Optional[float], list[str]]:
        """点位类能力的统计半径：按 0.1–3 km 上限裁剪并给出中文口径提示。"""
        geometry = site_geometry(site)
        warnings: list[str] = []
        radius_m: Optional[float] = None
        if geometry["kind"] == "circle":
            radius_m = float(geometry["radius_m"])
        elif geometry["kind"] == "wkt":
            return None, warnings  # 多边形直接用 wkt，面积由校验把关
        else:
            return None, warnings
        if radius_m > v.POI_RADIUS_KM[1] * 1000:
            warnings.append(
                f"同类点位统计半径按能力上限裁剪为 {int(v.POI_RADIUS_KM[1] * 1000)} 米（原围栏半径 {radius_m:.0f} 米）"
            )
            radius_m = v.POI_RADIUS_KM[1] * 1000
        return radius_m, warnings


# ===========================================================================
# Mock Provider（离线示例数据，不访问网络）
# ===========================================================================


class MockLocationProvider(BaseLocationProvider):
    """离线样例数据 Provider（默认，不访问网络）。"""

    name = "mock"
    is_mock = True

    #: 查询关键词 → 店型（用于候选点匹配）
    TYPE_KEYWORDS: dict[str, tuple[str, ...]] = {
        "mall": ("商场", "商圈", "购物中心", "mall", "商场店", "综合体"),
        "community": ("社区", "小区", "住宅", "community", "社区店", "街铺"),
        "street": ("街边", "临街", "street", "街边店"),
    }

    def __init__(
        self,
        *,
        fixture_dir: Optional[str | Path] = None,
        month: Optional[str] = None,
        fixtures: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        self.fixture_dir = Path(fixture_dir) if fixture_dir is not None else None
        self.month = month or (os.getenv("RIA_DATA_MONTH") or "202609")
        if fixtures is not None:
            self._fixtures = [dict(fx) for fx in fixtures]
        else:
            self._fixtures = fixture_loader.load_all_fixtures(self.fixture_dir)
        if not self._fixtures:
            raise RiaUnavailableError("未找到任何内置示例夹具（ria/location/fixtures/*.json）")

    # ---- 站点目录 / 输入解析 ----
    @property
    def fixtures(self) -> list[dict[str, Any]]:
        return self._fixtures

    def candidate_sites(self) -> list[SiteSpec]:
        """内置示例候选点（商场店 / 社区店），均标注 ``is_mock=True``。"""
        specs: list[SiteSpec] = []
        for fx in self._fixtures:
            spec = SiteSpec.from_dict(fx.get("site") or {})
            spec.month = spec.month or str(fx.get("fixture_month") or self.month)
            spec.is_mock = True
            spec.extra = {**dict(spec.extra or {}), "fixture_id": fx.get("fixture_id"), "sample": True}
            spec.source = SourceRef.mcp(
                tool="mock.fixtures",
                month=spec.month,
                label=f"内置示例候选点（mock）· {fx.get('label', '')}",
                is_mock=True,
                note="示例数据：非真实地址解析结果，非当前真实门店",
            )
            specs.append(spec)
        return specs

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        """按关键词 / 城市筛选内置示例候选点（按匹配度排序）；无命中时回落为全部候选点。"""
        text = (query or "").strip()
        city_text = (city or "").strip()
        candidates = self.candidate_sites()
        if not text and not city_text:
            for spec in candidates:
                spec.extra = {**spec.extra, "match": "all"}
            return candidates

        tokens = [token for token in re.split(r"[\s,，、/]+", text.lower()) if token]
        query_lower = text.lower()
        scored: list[tuple[int, SiteSpec]] = []
        for spec in candidates:
            city_ok = not city_text or city_text in (spec.city or "") or (spec.city or "") in city_text
            if not city_ok:
                continue
            score = 0
            type_keywords = [kw.lower() for kw in self.TYPE_KEYWORDS.get(spec.type, ())]
            name_parts = [
                part.lower()
                for part in (spec.name, spec.business_district or "", spec.address, spec.city or "")
                if part
            ]
            for keyword in type_keywords:
                if keyword in query_lower:
                    score += 3
            for part in name_parts:
                if part and part in query_lower:
                    score += 2
            for token in tokens:
                if any(keyword in token for keyword in type_keywords):
                    score += 3
                if any(token in part for part in name_parts):
                    score += 2
            if city_text:
                score += 1
            if score > 0:
                scored.append((score, spec))
        if scored:
            scored.sort(key=lambda item: -item[0])
            matched: list[SiteSpec] = []
            for _, spec in scored:
                spec.extra = {**spec.extra, "match": "keyword"}
                matched.append(spec)
            return matched
        for spec in candidates:
            spec.extra = {**spec.extra, "match": "fallback"}
        return candidates

    # ---- 夹具定位 ----
    def _fixture_for(self, site: SiteSpec) -> dict[str, Any]:
        for fx in self._fixtures:
            if str((fx.get("site") or {}).get("id")) == site.id:
                return fx
        for fx in self._fixtures:
            if str((fx.get("site") or {}).get("type")) == site.type:
                return fx
        return self._fixtures[0]

    def _mock_source(self, tool: str, month: Optional[str], params: Mapping[str, Any], *, note: str = "") -> SourceRef:
        return SourceRef.mcp(
            tool=tool,
            month=month,
            label=f"{_capability_label(tool)}（示例数据）",
            is_mock=True,
            params=dict(params),
            note=note or "示例数据：非真实 MCP 返回，非实时、非当前真实门店",
        )

    def _month_warnings(self, fixture: dict[str, Any], month: str) -> list[str]:
        fixture_month = str(fixture.get("fixture_month") or self.month)
        if month != fixture_month:
            return [
                f"内置示例数据按 {fixture_month} 口径整理，非实时；当前请求月份 {month} 与示例月份不同，数值不随月份变化"
            ]
        return []

    # ---- 可选增强：同行政区月级客流基准（示例数据，仅在显式开启/调用时返回）----
    def district_traffic_baseline(self, adcode: str, month: str) -> dict[str, Any]:
        """示例行政区基准（mock）：取同 adcode 示例夹具的综合日指数 × 0.70 作为示例基准。

        - 仅用于演示 ``district_relative`` 半校准；非真实行政区均值，带 ``is_mock=True`` 来源；
        - 默认不会自动附加到快照（需 ``RIA_LOCATION_DISTRICT_BASELINE=1`` 或显式调用）。
        """
        month = v.validate_month(month)
        code = str(adcode or "").strip()
        if not code:
            raise RiaValidationError("行政区代码 adcode 不能为空")
        fixture = None
        for fx in self._fixtures:
            if str((fx.get("site") or {}).get("adcode") or "") == code:
                fixture = fx
                break
        if fixture is None:
            raise RiaNotFoundError(f"示例夹具中没有 adcode={code} 的行政区基准示例数据")
        daily = fixture.get("daily_traffic") or {}
        weights = {"workday": 0.70, "weekend": 0.25, "holiday": 0.05}
        parts = [
            float(nz.to_number(daily.get(key)) or 0.0) * weight
            for key, weight in weights.items()
            if nz.to_number(daily.get(key)) is not None
        ]
        if not parts:
            raise RiaNotFoundError(f"示例夹具 adcode={code} 缺少日型客流，无法生成行政区基准示例")
        weighted_index = sum(parts)
        baseline_index = round(weighted_index * 0.70, 2)
        # 示例口径：同时给出与示例点位同面积的基准密度（便于离线演示 district_relative 的同口径半校准）
        site_block = fixture.get("site") or {}
        radius_m = nz.to_number(site_block.get("radius_m"))
        index_density = None
        if radius_m is not None and float(radius_m) > 0:
            area_km2 = 3.141592653589793 * (float(radius_m) / 1000.0) ** 2
            index_density = round(baseline_index / area_km2, 4)
        src = SourceRef.mcp(
            tool="mock.district_baseline",
            month=month,
            label="示例行政区基准（mock，非真实行政区均值）",
            is_mock=True,
            params={"adcode": code, "ds": month},
            note="示例行政区基准 = 同 adcode 示例点位综合日指数 × 0.70（模型示例，仅用于演示 district_relative 半校准）",
        )
        out = {
            "index": baseline_index,
            "month": month,
            "adcode": code,
            "scope": "district_example_mock",
            "source": src.to_dict(),
            "note": "示例数据（mock）：非真实行政区月级客流均值，仅用于离线演示 district_relative 半校准",
        }
        if index_density is not None:
            out["index_density"] = index_density
        return out

    # ---- 3 组能力 ----
    def demographics_profile(
        self,
        site: SiteSpec,
        month: str,
        *,
        stats_type: str = DEFAULT_STATS_TYPE,
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        stats_type = v.validate_stats_type(stats_type)
        profile_list = v.validate_profiles(
            list(v.DEFAULT_PROFILES) if profiles is None else profiles, max_items=v.MAX_FENCE_PROFILES
        )
        tgi_enabled = v.validate_poi_detail(tgi)
        poi_detail_enabled = v.validate_poi_detail(poi_detail)

        fx = self._fixture_for(site)
        demographics = nz.ensure_demographic_keys(copy.deepcopy(fx.get("demographics") or {}))
        demographics["stats_type"] = stats_type
        if not tgi_enabled:
            demographics["tgi"] = {}
        warnings = [
            f"示例数据（mock）：{fx.get('label', '示例夹具')}，非真实 MCP 返回；指数不是人数、非实时",
            *self._month_warnings(fx, month),
        ]
        if "poi_m_food" not in profile_list:
            warnings.append("请求未包含 poi_m_food 标签：示例数据的 dining_preference 仍按示例假设给出")

        geom = site_geometry(site)
        params = {
            "ds": month,
            "statsType": stats_type,
            "profile": ",".join(profile_list),
            "tgi": "true" if tgi_enabled else "false",
            "poiDetail": "true" if poi_detail_enabled else "false",
            "geometry": geom.get("kind"),
            "site_id": site.id,
        }
        return CapabilityResult(
            value=demographics,
            sources=[self._mock_source(TOOL_RESIDENT_FENCE, month, params)],
            raw={"fixture_id": fx.get("fixture_id"), "section": "demographics", "fixture_month": fx.get("fixture_month")},
            warnings=warnings,
        )

    def traffic_daily(
        self,
        site: SiteSpec,
        month: str,
        *,
        day_type: str = "weekend",
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        day_type = v.validate_day_type(day_type)
        profile_list = v.validate_profiles(
            ["uv"] if profiles is None else profiles, max_items=v.MAX_FENCE_PROFILES
        )
        v.validate_poi_detail(tgi)
        v.validate_poi_detail(poi_detail)

        fx = self._fixture_for(site)
        daily = fx.get("daily_traffic") or {}
        label_map = {"allday": None, "weekday": "workday", "weekend": "weekend", "holiday": "holiday"}
        key = label_map[day_type]
        if key is None:
            values = [nz.to_number(val) for val in daily.values()]
            values = [val for val in values if val is not None]
            uv = sum(values) / len(values) if values else None
        else:
            uv = nz.to_number(daily.get(key))

        visitor = nz.ensure_demographic_keys(copy.deepcopy(fx.get("visitor_profile") or {}))
        visitor["stats_type"] = "visit"
        visitor["uv_index"] = uv
        if day_type != "weekend":
            visitor["age_distribution"] = {}
            visitor["gender_distribution"] = {}
        warnings = [
            f"示例数据（mock）：{fx.get('label', '示例夹具')}，非真实 MCP 返回；指数不是人数、非实时",
            *self._month_warnings(fx, month),
        ]
        if day_type == "allday":
            warnings.append("示例夹具未单独提供整月（allday）口径，此处取工作日 / 周末 / 节假日三档均值")
        elif day_type != "weekend":
            warnings.append("示例夹具仅在周末口径下提供访客画像（年龄 / 性别），其他日型只返回客流指数")

        params = {
            "ds": month,
            "dayType": day_type,
            "profile": ",".join(profile_list),
            "site_id": site.id,
        }
        return CapabilityResult(
            value=visitor,
            sources=[self._mock_source(TOOL_FLOW_FENCE_DAILY, month, params)],
            raw={"fixture_id": fx.get("fixture_id"), "section": "daily_traffic", "day_type": day_type},
            warnings=warnings,
        )

    def traffic_hourly(
        self,
        site: SiteSpec,
        month: str,
        *,
        hours: Optional[Sequence[int]] = None,
        day_type: str = "weekend",
    ) -> CapabilityResult:
        month = v.validate_month(month)
        day_type = v.validate_day_type(day_type)
        requested = v.validate_hours(hours if hours is not None else list(DEFAULT_HOURS))

        fx = self._fixture_for(site)
        fixture_hours = {str(int(k)): float(nz.to_number(val) or 0.0) for k, val in (fx.get("hourly_traffic") or {}).items()}
        available = [int(h) for h in fixture_hours if int(h) in requested]
        warnings = [
            f"示例数据（mock）：{fx.get('label', '示例夹具')}，非真实 MCP 返回；指数不是人数、非实时",
            *self._month_warnings(fx, month),
        ]
        if not available:
            available = sorted(int(h) for h in fixture_hours)
            warnings.append("请求的小时段在示例夹具中不存在，已返回夹具现有小时（非真实数据）")
        elif len(available) < len(requested):
            missing = sorted(set(requested) - set(available))
            warnings.append(f"示例夹具仅覆盖部分时段，缺少小时：{','.join(str(h) for h in missing)}（不臆造缺失小时）")

        value = {str(h): fixture_hours[str(h)] for h in sorted(available)}
        params = {
            "ds": month,
            "dayType": day_type,
            "hours": ",".join(str(h) for h in sorted(available)),
            "profile": "uv",
            "site_id": site.id,
        }
        return CapabilityResult(
            value=value,
            sources=[self._mock_source(TOOL_FLOW_FENCE_HOURLY, month, params)],
            raw={"fixture_id": fx.get("fixture_id"), "section": "hourly_traffic", "day_type": day_type},
            warnings=warnings,
        )

    def competition(
        self,
        site: SiteSpec,
        month: str,
        *,
        code: Optional[str] = None,
        radius_m: Optional[float] = None,
        with_detail: bool = False,
        fields: Optional[Sequence[str]] = None,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        fx = self._fixture_for(site)
        fixture_comp = copy.deepcopy(fx.get("competition") or {})
        fixture_code = str(fixture_comp.get("category_code") or DEFAULT_COMPETITION_CODE)
        codes = resolve_codes(code if code is not None else fixture_code, kind="category")
        with_detail = v.validate_poi_detail(with_detail)
        if fields is not None:
            v.validate_poi_fields(fields)

        if radius_m is not None:
            radius_m = v.validate_radius_m(radius_m, scope="poi", label="点位查询圆形半径")
        else:
            radius_m = float(fixture_comp.get("radius_m") or 1000.0)

        warnings = [
            f"示例数据（mock）：{fx.get('label', '示例夹具')}，非真实 MCP 返回",
            *self._month_warnings(fx, month),
        ]
        if codes[0] != fixture_code:
            warnings.append(
                f"示例夹具只提供 {fixture_code}（{fixture_comp.get('category_name', '')}）的竞争数据；"
                f"请求代码 {codes[0]} 仍返回示例数值，仅用于离线演示"
            )
        if abs(radius_m - float(fixture_comp.get("radius_m") or radius_m)) > 1e-6:
            warnings.append(
                f"示例数据的点位统计半径固定为 {fixture_comp.get('radius_m')} 米，请求半径 {radius_m:.0f} 米不改变示例数值"
            )

        items = list(fixture_comp.get("items") or [])
        if not with_detail:
            items = []
            warnings.append("未开启点位明细（poiDetail=false，避免浪费额度）；count / density 仍可用")
        truncated = bool(fixture_comp.get("items_truncated")) if with_detail else False

        value = nz.build_competition_block(
            category_code=codes[0],
            category_name=code_summary(codes[0], kind="category").get("name") or str(fixture_comp.get("category_name") or ""),
            radius_m=radius_m,
            count=int(fixture_comp.get("count") or 0),
            queried_count=fixture_comp.get("queried_count"),
            items=items,
            items_truncated=truncated,
        )
        params = {
            "ds": month,
            "code": ",".join(codes),
            "radius_m": radius_m,
            "site_id": site.id,
        }
        sources = [self._mock_source(TOOL_POI_COUNT, month, params)]
        if with_detail:
            sources.append(self._mock_source(TOOL_POI_DETAIL, month, {**params, "fields": list(fields or v.DEFAULT_POI_FIELDS)}))
        return CapabilityResult(
            value=value,
            sources=sources,
            raw={"fixture_id": fx.get("fixture_id"), "section": "competition", "with_detail": with_detail},
            warnings=warnings,
        )

    def reach(
        self,
        site: SiteSpec,
        *,
        minutes: int = DEFAULT_REACH_MINUTES,
        mode: str = "walk",
    ) -> CapabilityResult:
        if mode not in REACH_MODES:
            raise RiaValidationError(f"出行方式非法：{mode!r}，可选 walk（步行）/ bike（骑行）/ drive（驾车）")
        if mode == "walk":
            minutes_value = v.validate_walk_minutes(minutes)
        else:
            minutes_value = int(v.validate_drive_condition(mode=mode, radius=minutes, condition="time_origin")["radius"])

        fx = self._fixture_for(site)
        block = (fx.get("reach") or {}).get(mode) or {}
        if not block:
            raise RiaUnavailableError(f"示例夹具未提供 {mode} 可达圈数据")
        keys = sorted(int(float(k)) for k in block)
        chosen = minutes_value if minutes_value in keys else keys[0]
        warnings = [
            f"示例数据（mock）：{fx.get('label', '示例夹具')}，非真实 MCP 返回",
        ]
        if chosen != minutes_value:
            warnings.append(
                f"示例夹具只提供 {mode} 的 {','.join(str(k) for k in keys)} 分钟档位，已改用 {chosen} 分钟档（非真实数据）"
            )
        area = nz.to_number(block[str(chosen)])
        tool = TOOL_REACH_WALK if mode == "walk" else TOOL_REACH_DRIVE_RIDE
        params = {"site_id": site.id, "minutes": chosen, "mode": mode}
        return CapabilityResult(
            value={"minutes": chosen, "area_km2": area, "mode": mode},
            sources=[self._mock_source(tool, None, params)],
            raw={"fixture_id": fx.get("fixture_id"), "section": f"reach.{mode}"},
            warnings=warnings,
        )


# ===========================================================================
# MCP Provider（真实云睿 MCP；只在显式 mcp 模式 + 有凭证时联网）
# ===========================================================================


class McpLocationProvider(BaseLocationProvider):
    """真实云睿 MCP Provider（MVP 9 项能力）。

    - 需要 ``AMAP_MCP_URL`` / ``AMAP_MCP_TOKEN``；缺失时抛中文 ``RiaUnavailableError``；
    - ``RIA_REAL_MCP=0`` 可硬关闭真实调用（用于验收/演示环境强制离线）；
    - ``resolve_sites`` 走 ``amap_v3_place_text``（POI 关键字搜索）；若未配置 MCP 但配置了
      ``AMAP_API_KEY``，回落到高德 REST 地理编码（``amap_service``）。
    """

    name = "mcp"
    is_mock = False

    def __init__(self, client: Optional[McpClient] = None, *, handshake: bool = True) -> None:
        self._client = client if client is not None else McpClient(handshake=handshake)
        self.last_charge_cnt: Optional[float] = None
        #: 当前公开方法调用链的积分统计栈：每层 [累计积分, 是否读到过 chargeCnt]
        self._charge_frames: list[list[Any]] = []

    # ---- 积分累计（每次公开方法独立统计；嵌套调用不清零外层）----
    def _charge_begin(self) -> None:
        self._charge_frames.append([0.0, False])

    def _charge_end(self) -> Optional[float]:
        """结束一层统计；最外层结束时把累计值写入 ``last_charge_cnt``（全缺失则为 None）。"""
        if not self._charge_frames:
            return self.last_charge_cnt
        total, seen = self._charge_frames.pop()
        value = round(float(total), 4) if seen else None
        if not self._charge_frames:
            self.last_charge_cnt = value
        return value

    def _charge_add(self, credits: Optional[float]) -> None:
        """累加一次工具调用的 ``chargeCnt``（None 表示该次未返回 chargeCnt，不计入也不当作 0）。"""
        if credits is None:
            return
        credit = float(credits)
        if not self._charge_frames:
            base = 0.0 if self.last_charge_cnt is None else float(self.last_charge_cnt)
            self.last_charge_cnt = round(base + credit, 4)
            return
        for frame in self._charge_frames:
            frame[0] += credit
            frame[1] = True

    def _current_charge(self) -> Optional[float]:
        """当前层已累计的积分（未读到过 chargeCnt 返回 None，便于与真实的 0.0 区分）。"""
        if not self._charge_frames:
            return self.last_charge_cnt
        total, seen = self._charge_frames[-1]
        return round(float(total), 4) if seen else None

    # ---- 网络开关与底层调用 ----
    def _assert_network_allowed(self) -> None:
        flag = (os.getenv(REAL_MCP_ENV) or "").strip().lower()
        if flag in ("0", "false", "no", "off"):
            raise RiaUnavailableError(
                f"真实 MCP 调用已被环境变量 {REAL_MCP_ENV}=0 关闭；请改用 mock 模式（LOCATION_PROVIDER=mock），"
                f"或移除 {REAL_MCP_ENV}=0 后重试"
            )
        if not self._client.is_configured:
            self._client._require_credentials()
        # 测试环境（pytest）默认禁止真实联网：除非显式 RIA_REAL_MCP=1 或注入了离线 transport
        if (os.getenv("PYTEST_CURRENT_TEST") or "").strip() and not self._client.is_offline_transport:
            if flag not in ("1", "true", "yes", "on"):
                raise RiaUnavailableError(
                    "检测到测试环境（pytest）：真实云睿 MCP 调用默认禁止（测试必须离线）。"
                    f"请改用 mock 模式（LOCATION_PROVIDER=mock）或注入离线 transport；"
                    f"确需真实冒烟请显式设置 {REAL_MCP_ENV}=1"
                )

    def _call_tool(self, tool: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_network_allowed()
        payload = self._client.call_tool(tool, dict(arguments))
        self._charge_add(nz.charge_credits(payload))
        if not nz.is_success_payload(payload):
            raise RiaUnavailableError(
                f"云睿 MCP 工具 {tool} 返回失败：{nz.payload_message(payload) or '无错误说明'}"
            )
        return payload

    def _source(self, tool: str, month: Optional[str], params: Mapping[str, Any]) -> SourceRef:
        return SourceRef.mcp(
            tool=tool,
            month=month,
            label=f"{_capability_label(tool)}（{tool}）",
            is_mock=False,
            params=dict(params),
            retrieved_at=self._client.last_retrieved_at or now_iso(),
            note="数据为相对指数 / 占比（非人数、非实时）；口径见 ria/location/tool_registry.json",
        )

    # ---- 站点几何 → 工具参数 ----
    def _fence_args(self, site: SiteSpec) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """返回 (围栏类型, 工具参数, 几何描述)。"""
        geometry = site_geometry(site)
        if geometry["kind"] == "aoi":
            return "aoi", {"aoiId": geometry["aoi_id"]}, geometry
        if geometry["kind"] == "wkt":
            area = v.validate_wkt(geometry["wkt"], scope="fence")
            return "wkt", {"type": "wkt", "wkt": geometry["wkt"]}, {**geometry, "area_km2": area}
        if geometry["kind"] == "circle":
            radius_km = v.validate_radius_km(
                float(geometry["radius_m"]) / 1000.0, scope="fence", label="圆形围栏半径"
            )
            xy = f"{geometry['longitude']},{geometry['latitude']}"
            return "circle", {"type": "circle", "xy": xy, "radius": f"{radius_km:g}"}, {**geometry, "radius_km": radius_km}
        raise RiaValidationError("该能力需要商圈 aoiId 或自定义围栏（圆形 / 闭合多边形），请检查点位定义")

    def _poi_region_args(self, site: SiteSpec, radius_m: Optional[float]) -> tuple[dict[str, Any], Optional[float], Optional[float]]:
        """点位类区域参数 → ({"type","typeInfo"}, radius_m, area_km2)。"""
        geometry = site_geometry(site)
        if geometry["kind"] == "aoi":
            return {"type": "aoi", "typeInfo": geometry["aoi_id"]}, None, None
        if geometry["kind"] == "wkt":
            area = v.validate_wkt(geometry["wkt"], scope="poi")
            return {"type": "wkt", "typeInfo": geometry["wkt"]}, None, area
        if geometry["kind"] == "circle":
            radius_km = v.validate_radius_km(
                float(radius_m if radius_m is not None else geometry["radius_m"]) / 1000.0,
                scope="poi",
                label="点位查询圆形半径",
            )
            type_info = f"{geometry['longitude']},{geometry['latitude']},{radius_km:g}"
            return {"type": "circle", "typeInfo": type_info}, radius_km * 1000.0, None
        if geometry["kind"] == "adcode":
            raise RiaValidationError("行业分类查询不支持行政区范围（adcode），请改用圆形 / 商圈 / 围栏点位")
        raise RiaValidationError("点位缺少可用于点位查询的几何信息")

    # ---- 输入解析 ----
    @_track_charge
    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        """把商圈 / 地址 / 地标名解析为候选点位（MCP POI 关键字搜索；缺 MCP 时回落高德 REST）。"""
        text = (query or "").strip()
        if not text:
            raise RiaValidationError("请输入要查询的商圈 / 地址 / 地标名称")
        city_text = (city or "").strip()

        if self._client.is_configured:
            args: dict[str, Any] = {"keywords": text}
            if city_text:
                args["city"] = city_text
                args["citylimit"] = True
            payload = self._call_tool(TOOL_PLACE_TEXT, args)
            pois = nz.normalize_place_text(payload)
            candidates = [
                self._candidate_from_poi(poi, index=idx)
                for idx, poi in enumerate(pois[:MAX_CANDIDATES])
            ]
            if not candidates:
                raise RiaValidationError(
                    f"未解析到候选点位：{text!r}；请尝试更具体的地标名，或手工填写经纬度 / 选择内置示例点"
                )
            return candidates

        # 回落到高德 REST 地理编码（需要 AMAP_API_KEY）
        try:
            from amap_service import geocode_address  # 延迟导入，避免 mock 模式触发依赖
        except Exception as exc:  # pragma: no cover - 依赖异常兜底
            raise RiaUnavailableError(
                "未配置云睿 MCP 凭证且高德 REST 不可用；请改用 mock 模式，或手工填写经纬度"
            ) from exc
        result = geocode_address(text, city=city_text or None)
        spec = SiteSpec(
            id=f"amap-geocode-{abs(hash((text, city_text))) % 10**8}",
            name=result.get("formatted_address") or text,
            type="street",
            address=result.get("formatted_address") or text,
            longitude=float(result["longitude"]),
            latitude=float(result["latitude"]),
            adcode=result.get("adcode") or None,
            radius_m=1000.0,
            wkt=f"CIRCLE({float(result['longitude']):.4f} {float(result['latitude']):.4f}, 1000)",
            city=city_text or result.get("city") or None,
            is_mock=False,
            source=SourceRef.public(
                label="高德 REST 地理编码（AMAP_API_KEY）",
                url="https://restapi.amap.com/v3/geocode/geo",
                params={"address": text, "city": city_text},
            ),
            extra={"resolver": "amap_rest_geocode"},
        )
        return [spec]

    def _candidate_from_poi(self, poi: Mapping[str, Any], *, index: int) -> SiteSpec:
        location = str(poi.get("location") or "")
        lon, lat = v.validate_xy(location) if location else (None, None)
        name = str(poi.get("name") or "").strip() or f"候选点{index + 1}"
        type_text = str(poi.get("type") or "")
        keytag = str(poi.get("keytag") or "")
        typecode = str(poi.get("typecode") or "")
        site_type = "street"
        if "购物中心" in type_text or typecode.startswith("0601"):
            site_type = "mall"
        elif any(token in type_text for token in ("住宅区", "社区", "小区", "别墅")):
            site_type = "community"
        elif keytag == "商圈" or "特色商业街" in type_text or "商务住宅" in type_text:
            site_type = "street"
        business_district = name if keytag == "商圈" else None
        wkt = f"CIRCLE({lon:.4f} {lat:.4f}, 1000)" if lon is not None and lat is not None else None
        return SiteSpec(
            id=f"poi-{poi.get('id') or index}",
            name=name,
            type=site_type,
            address=str(poi.get("address") or ""),
            longitude=lon,
            latitude=lat,
            adcode=None,
            radius_m=1000.0,
            wkt=wkt,
            city=str(poi.get("cityname") or "") or None,
            business_district=business_district,
            is_mock=False,
            source=SourceRef.mcp(
                tool=TOOL_PLACE_TEXT,
                month=None,
                label="高德 POI 关键字搜索（候选点解析）",
                is_mock=False,
                params={"poi_id": poi.get("id"), "typecode": typecode},
                note="响应不含 aoiId；候选点半径默认 1000 米，可在界面调整",
            ),
            extra={
                "typecode": typecode,
                "poi_type": type_text,
                "keytag": keytag,
                "district": poi.get("adname"),
                "resolver": "mcp_place_text",
            },
        )

    @_track_charge
    def district_traffic_baseline(self, adcode: str, month: str) -> dict[str, Any]:
        """真实模式：调用 ``amap_gapi_month_adcode_flow_insight`` 取同行政区月级客流指数（计 1 次调用/积分）。

        只在 ``RIA_LOCATION_DISTRICT_BASELINE=1``（自动附加）或显式调用时执行；
        与 ``fetch_snapshot`` 一样受 ``RIA_REAL_MCP=0`` 硬关闭与缓存/额度保护约束。
        """
        month = v.validate_month(month)
        code = str(adcode or "").strip()
        if not code or not code.isdigit() or not (2 <= len(code) <= 6):
            raise RiaValidationError(
                f"行政区代码 adcode 非法：{adcode!r}（需为 2–6 位数字，如 510104）"
            )
        args = {"ds": month, "adcode": code, "dayType": "allday", "profile": "uv"}
        payload = self._call_tool(TOOL_FLOW_ADCODE_DAILY, args)
        query = nz.extract_query(payload)
        index = nz.to_number(query.get("uv", query.get("uv_index"))) if isinstance(query, Mapping) else None
        if index is None or index <= 0:
            raise RiaUnavailableError(
                f"行政区 {code} 月级客流基准返回缺少有效 uv 指数（月份 {month}）"
            )
        src = self._source(TOOL_FLOW_ADCODE_DAILY, month, args)
        return {
            "index": float(index),
            "month": month,
            "adcode": code,
            "day_type": "allday",
            "scope": "adcode_month_daily_index",
            "source": src.to_dict(),
            "note": (
                f"云睿 MCP {TOOL_FLOW_ADCODE_DAILY}（adcode={code}, ds={month}, dayType=allday, profile=uv）；"
                "指数为相对指数、月均数据非实时，不是人数"
            ),
        }

    @_track_charge
    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        """取点位月级快照（外层累计本次所有工具调用的 chargeCnt，嵌套调用不清零）。"""
        return super().fetch_snapshot(site, month)

    # ---- 3 组能力 ----
    @_track_charge
    def demographics_profile(
        self,
        site: SiteSpec,
        month: str,
        *,
        stats_type: str = DEFAULT_STATS_TYPE,
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        stats_type = v.validate_stats_type(stats_type)
        profile_list = v.validate_profiles(
            list(v.DEFAULT_PROFILES) if profiles is None else profiles, max_items=v.MAX_FENCE_PROFILES
        )
        tgi_enabled = v.validate_poi_detail(tgi)
        poi_detail_enabled = v.validate_poi_detail(poi_detail)

        fence_kind, fence_args, geometry = self._fence_args(site)
        warnings: list[str] = [INDEX_IS_NOT_PEOPLE_NOTE]
        if fence_kind == "aoi":
            tool = TOOL_RESIDENT_AOI
            args = {"ds": month, "aoiId": fence_args["aoiId"], "statsType": stats_type, "profile": ",".join(profile_list)}
            if tgi_enabled or poi_detail_enabled:
                warnings.append("商圈（aoiId）常驻分析工具不支持 tgi / poiDetail 开关，已忽略这两个选项")
        else:
            tool = TOOL_RESIDENT_FENCE
            args = {
                "ds": month,
                "statsType": stats_type,
                "profile": ",".join(profile_list),
                "poiDetail": "true" if poi_detail_enabled else "false",
                "tgi": "true" if tgi_enabled else "false",
                **fence_args,
            }
            if poi_detail_enabled:
                warnings.append(f"poiDetail 已开启：底层最多返回 {v.MAX_POI_DETAIL} 条关联点位明细，可能增加积分消耗")

        payload = self._call_tool(tool, args)
        data = nz.unwrap_data(payload)
        value = nz.normalize_demographics(nz.extract_query(payload), stats_type=stats_type)
        if tgi_enabled and data.get("tgi") is not None:
            value["tgi"] = nz.normalize_tgi(data.get("tgi"))
        detail = data.get("poiInfoDetail")
        if poi_detail_enabled and detail:
            value["raw_metrics"] = {**dict(value.get("raw_metrics") or {}), "poi_info_detail_count": len(detail) if isinstance(detail, list) else None}
            if isinstance(detail, list) and len(detail) >= v.MAX_POI_DETAIL:
                warnings.append(f"关联点位明细达到底层上限 {v.MAX_POI_DETAIL} 条，可能被截断")
        if geometry.get("kind") == "circle":
            warnings.append(
                f"自定义围栏按覆盖网格汇总：网格内去重、网格间不去重（半径 {geometry.get('radius_km')} 公里）"
            )
        return CapabilityResult(
            value=value,
            sources=[self._source(tool, month, args)],
            raw={tool: payload},
            warnings=warnings,
            charge_cnt=self._current_charge(),
        )

    @_track_charge
    def traffic_daily(
        self,
        site: SiteSpec,
        month: str,
        *,
        day_type: str = "weekend",
        profiles: Optional[Sequence[str]] = None,
        tgi: bool = False,
        poi_detail: bool = False,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        day_type = v.validate_day_type(day_type)
        profile_list = v.validate_profiles(
            ["uv"] if profiles is None else profiles, max_items=v.MAX_FENCE_PROFILES
        )
        tgi_enabled = v.validate_poi_detail(tgi)
        poi_detail_enabled = v.validate_poi_detail(poi_detail)

        fence_kind, fence_args, _ = self._fence_args(site)
        warnings: list[str] = [
            INDEX_IS_NOT_PEOPLE_NOTE,
            "月均天级客流 = 所选日型汇总后除以对应天数，不是实时客流",
        ]
        if fence_kind == "aoi":
            tool = TOOL_FLOW_AOI_DAILY
            args = {
                "ds": month,
                "aoiId": fence_args["aoiId"],
                "dayType": day_type,
                "profile": ",".join(profile_list),
            }
            if tgi_enabled or poi_detail_enabled:
                warnings.append("商圈（aoiId）客流分析工具不支持 tgi / poiDetail 开关，已忽略这两个选项")
        else:
            tool = TOOL_FLOW_FENCE_DAILY
            args = {
                "ds": month,
                "dayType": day_type,
                "profile": ",".join(profile_list),
                "poiDetail": "true" if poi_detail_enabled else "false",
                "tgi": "true" if tgi_enabled else "false",
                **fence_args,
            }

        payload = self._call_tool(tool, args)
        value = nz.normalize_demographics(nz.extract_query(payload), stats_type="visit")
        if tgi_enabled:
            tgi_data = nz.unwrap_data(payload).get("tgi")
            if tgi_data is not None:
                value["tgi"] = nz.normalize_tgi(tgi_data)
        return CapabilityResult(
            value=value,
            sources=[self._source(tool, month, args)],
            raw={tool: payload},
            warnings=warnings,
            charge_cnt=self._current_charge(),
        )

    @_track_charge
    def traffic_hourly(
        self,
        site: SiteSpec,
        month: str,
        *,
        hours: Optional[Sequence[int]] = None,
        day_type: str = "weekend",
    ) -> CapabilityResult:
        month = v.validate_month(month)
        day_type = v.validate_day_type(day_type)
        hour_list = v.validate_hours(hours if hours is not None else list(DEFAULT_HOURS))

        fence_kind, fence_args, _ = self._fence_args(site)
        if fence_kind == "aoi":
            tool = TOOL_FLOW_AOI_HOURLY
            args = {
                "ds": month,
                "aoiId": fence_args["aoiId"],
                "dayType": day_type,
                "hours": ",".join(str(h) for h in hour_list),
                "profile": "uv",
            }
        else:
            tool = TOOL_FLOW_FENCE_HOURLY
            args = {
                "ds": month,
                "dayType": day_type,
                "hours": ",".join(str(h) for h in hour_list),
                "profile": "uv",
                **fence_args,
            }
        payload = self._call_tool(tool, args)
        value = nz.normalize_hourly_traffic(nz.extract_query(payload))
        warnings = [INDEX_IS_NOT_PEOPLE_NOTE, "月均小时级为所选月份与日型下的平均小时指数，不是实时数据"]
        missing = sorted(set(hour_list) - {int(h) for h in value})
        if missing:
            warnings.append(f"底层未返回以下小时数据：{','.join(str(h) for h in missing)}")
        return CapabilityResult(
            value=value,
            sources=[self._source(tool, month, args)],
            raw={tool: payload},
            warnings=warnings,
            charge_cnt=self._current_charge(),
        )

    @_track_charge
    def competition(
        self,
        site: SiteSpec,
        month: str,
        *,
        code: Optional[str] = None,
        radius_m: Optional[float] = None,
        with_detail: bool = False,
        fields: Optional[Sequence[str]] = None,
    ) -> CapabilityResult:
        month = v.validate_month(month)
        codes = resolve_codes(code if code is not None else DEFAULT_COMPETITION_CODE, kind="category")
        with_detail = v.validate_poi_detail(with_detail)
        field_list = v.validate_poi_fields(fields) if fields is not None else list(v.DEFAULT_POI_FIELDS)

        region, radius_m_value, area_km2 = self._poi_region_args(site, radius_m)
        args: dict[str, Any] = {
            "ds": month,
            "type": region["type"],
            "typeInfo": region["typeInfo"],
            "brandOrCategory": "category",
            "code": ",".join(codes),
        }
        count_payload = self._call_tool(TOOL_POI_COUNT, args)
        counts = nz.normalize_poi_count(count_payload, codes=codes)
        sources = [self._source(TOOL_POI_COUNT, month, args)]
        raw: dict[str, Any] = {TOOL_POI_COUNT: count_payload}
        warnings = [
            "点位数量为「点位记录数」，可能包含同一商场分区，不等同于独立门店数",
        ]

        items: list[dict[str, Any]] = []
        items_truncated = False
        queried_count = int(counts.get("count") or 0)
        if with_detail:
            detail_args = {**args, "fields": ",".join(field_list)}
            detail_payload = self._call_tool(TOOL_POI_DETAIL, detail_args)
            center = None
            geometry = site_geometry(site)
            if geometry["kind"] == "circle":
                center = (geometry["longitude"], geometry["latitude"])
            detail = nz.normalize_poi_items(detail_payload, limit=v.MAX_POI_DETAIL, center=center)
            items = detail["items"]
            items_truncated = bool(detail["items_truncated"])
            queried_count = max(queried_count, int(detail.get("queried_count") or 0))
            sources.append(self._source(TOOL_POI_DETAIL, month, detail_args))
            raw[TOOL_POI_DETAIL] = detail_payload
            if items_truncated:
                warnings.append(f"点位明细已按底层上限 {v.MAX_POI_DETAIL} 条截断")
        else:
            warnings.append("未开启点位明细（poiDetail=false，避免浪费积分）；仅返回数量与密度")

        count_total = sum(counts["counts"].values()) if counts["counts"] else int(counts["count"])
        if radius_m_value is not None:
            value = nz.build_competition_block(
                category_code=codes[0],
                category_name=code_summary(codes[0], kind="category").get("name") or "",
                radius_m=radius_m_value,
                count=count_total,
                queried_count=queried_count,
                items=items,
                items_truncated=items_truncated,
            )
        else:
            value = nz.build_competition_block(
                category_code=codes[0],
                category_name=code_summary(codes[0], kind="category").get("name") or "",
                radius_m=None,
                count=count_total,
                queried_count=queried_count,
                items=items,
                items_truncated=items_truncated,
            )
            if area_km2:
                value["density_per_km2"] = round(count_total / area_km2, 2)
                value["area_km2"] = round(area_km2, 4)
        return CapabilityResult(
            value=value,
            sources=sources,
            raw=raw,
            warnings=warnings,
            charge_cnt=self._current_charge(),
        )

    @_track_charge
    def reach(
        self,
        site: SiteSpec,
        *,
        minutes: int = DEFAULT_REACH_MINUTES,
        mode: str = "walk",
    ) -> CapabilityResult:
        if mode not in REACH_MODES:
            raise RiaValidationError(f"出行方式非法：{mode!r}，可选 walk（步行）/ bike（骑行）/ drive（驾车）")
        lon, lat = _site_center(site)
        if mode == "walk":
            minutes_value = v.validate_walk_minutes(minutes)
            args = {"xy": f"{lon},{lat}", "typeInfo": minutes_value}
            payload = self._call_tool(TOOL_REACH_WALK, args)
            data = nz.normalize_reach_walk(payload, minutes=minutes_value)
            if data.get("pending") or data.get("area_km2") is None:
                raise RiaUnavailableError(
                    "步行可达圈首次查询返回「准备中」（尚未生成完成）：请约 1 秒后重试一次；"
                    f"底层提示：{data.get('notice') or '无'}"
                )
            value = {"minutes": minutes_value, "area_km2": data["area_km2"], "mode": "walk", "wkt": data.get("wkt")}
            warnings = ["步行可达圈按中心点与时长查询，不按月份统计；面积为服务覆盖参考"]
            return CapabilityResult(
                value=value,
                sources=[self._source(TOOL_REACH_WALK, None, args)],
                raw={TOOL_REACH_WALK: payload},
                warnings=warnings,
                charge_cnt=self._current_charge(),
            )

        condition = v.validate_drive_condition(mode=mode, radius=minutes, condition="time_origin")
        args = {
            "x": lon,
            "y": lat,
            "mode": condition["mode_code"],
            "type": condition["condition_code"],
            "radius": condition["radius"],
        }
        payload = self._call_tool(TOOL_REACH_DRIVE_RIDE, args)
        data = nz.normalize_reach_drive_ride(payload)
        value = {"minutes": condition["radius"], "area_km2": data.get("area_km2"), "mode": mode, "wkt": data.get("wkt")}
        warnings = ["驾车 / 骑行可达圈建议作为扩展口径；默认仅步行可达圈进入 MVP 快照"]
        return CapabilityResult(
            value=value,
            sources=[self._source(TOOL_REACH_DRIVE_RIDE, None, args)],
            raw={TOOL_REACH_DRIVE_RIDE: payload},
            warnings=warnings,
            charge_cnt=self._current_charge(),
        )


# ===========================================================================
# 入口
# ===========================================================================


def get_provider(
    mode: Optional[str] = None,
    *,
    use_cache: Optional[bool] = None,
    cache_path: Optional[str | Path] = None,
    store: Optional[LocationStore] = None,
) -> LocationProvider:
    """按 mode 或环境变量 ``LOCATION_PROVIDER`` 返回 Provider（mock 为默认）。

    - ``mock``：``MockLocationProvider``（离线示例数据，不访问网络）；
    - ``mcp``：``McpLocationProvider``（真实云睿 MCP，需要凭证）；
    - 默认套 ``CachingLocationProvider``（缓存 + 额度保护）：``RIA_LOCATION_CACHE=0`` 可关闭，
      ``RIA_LOCATION_CACHE_PATH`` 可改缓存路径（默认 ``data/location_cache.json``）。
    """
    resolved = (mode or os.getenv("LOCATION_PROVIDER") or "mock").strip().lower()
    if resolved in ("mock", "sample", "样例"):
        inner: BaseLocationProvider = MockLocationProvider()
    elif resolved in ("mcp", "real", "live"):
        inner = McpLocationProvider()
    else:
        raise RiaValidationError(f"未知的位置数据模式：{resolved!r}（可选 mock / mcp）")

    if use_cache is None:
        flag = (os.getenv("RIA_LOCATION_CACHE") or "1").strip().lower()
        use_cache = flag not in ("0", "false", "no", "off")
    if not use_cache and store is None:
        return inner
    location_store = store if store is not None else LocationStore(path=cache_path)
    return CachingLocationProvider(inner, location_store, cache_enabled=bool(use_cache))


def invalidate_cache(
    *, provider: Optional[str] = None, tool: Optional[str] = None, month: Optional[str] = None,
    cache_path: Optional[str | Path] = None,
) -> int:
    """手动失效缓存条目（按 provider / tool / month 过滤，都不传 = 清空全部）。"""
    store = LocationStore(path=cache_path)
    removed = store.invalidate(provider=provider, tool=tool, month=month)
    store.save()
    return removed


def cache_quota_status(cache_path: Optional[str | Path] = None) -> dict[str, Any]:
    """查看缓存统计与调用额度估算（UI 可用于展示「已用调用次数 / 估算剩余积分」）。"""
    return LocationStore(path=cache_path).quota_status()
