"""云睿 MCP 能力 ↔ 工具映射与 ``tool_registry.json`` 读写。

``tool_registry.json`` 是本项目对云睿 MCP 的「真实工具清单 + 参数结构 + 能力映射」记录，
由 2026-12-29 的只读探测（``initialize`` + ``tools/list`` + 3 次只读数据调用，共 5 次请求）
生成；MVP 的 9 项能力标 ``mvp: true``，其余 8 项能力与网关附带工具标 ``mvp: false``（保留扩展位）。

重建方式（需显式开关，且会计入真实调用次数）::

    RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe --write-registry
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().with_name("tool_registry.json")

#: 17 项能力（能力介绍 HTML 目录）中本项目 MVP 接入的 9 项 + 其余 8 项可选能力。
#: ``constraints`` 逐条对应 HTML 的输入说明与 tools/list 的 inputSchema。
CAPABILITIES: tuple[dict[str, Any], ...] = (
    # ---- MVP 9 项 ----
    {
        "id": "resident_aoi_month",
        "index": 2,
        "name": "常驻分析－商圈－月级",
        "group": "常驻分析",
        "scope": "aoi",
        "granularity": "month",
        "mvp": True,
        "tool": "amap_gapi_month_aoi_pmnt_insight",
        "params": ["ds", "aoiId", "statsType", "profile"],
        "constraints": [
            "ds: YYYYMM 字符串，最多可查最近 12 个月（以服务校验为准）",
            "aoiId: 单个商圈标识（本项目工具链无法从地名反查 aoiId，通常改用围栏形态）",
            "statsType: home / work / permanent / active，必填",
            "profile: 必填，英文逗号分隔，可选 78 个洞察标签，不得自动填充默认值",
        ],
    },
    {
        "id": "resident_wkt_month",
        "index": 7,
        "name": "常驻分析－自定义围栏－月级",
        "group": "常驻分析",
        "scope": "fence",
        "granularity": "month",
        "mvp": True,
        "tool": "amap_gapi_month_wkt_pmnt_insight",
        "params": ["ds", "type", "xy", "radius", "wkt", "statsType", "profile", "poiDetail", "tgi"],
        "constraints": [
            "ds: YYYYMM 字符串",
            "type: circle / wkt",
            "circle: xy=经度,纬度 字符串 + radius=0.1–5 公里（字符串）",
            "wkt: 首尾闭合坐标串，面积 0.005–80 平方公里",
            "profile: 必填，最多 20 项（围栏口径）",
            "poiDetail: 'true'/'false'（默认 false，上限 200 条相关 POI）",
            "tgi: 'true'/'false'（默认 false，1 为城市基准、不是百分比、不含 uv）",
            "statsType: home / work / permanent / active",
        ],
    },
    {
        "id": "flow_aoi_daily",
        "index": 4,
        "name": "客流分析－商圈－月均天级",
        "group": "客流分析",
        "scope": "aoi",
        "granularity": "daily",
        "mvp": True,
        "tool": "amap_gapi_month_aoi_flow_insight",
        "params": ["ds", "aoiId", "dayType", "profile"],
        "constraints": [
            "dayType: allday / weekday / weekend / holiday（必填，一次一种日型）",
            "profile: 必填，78 个标签",
            "月均天级 = 所选日型汇总后除以对应天数，非实时",
        ],
    },
    {
        "id": "flow_aoi_hourly",
        "index": 6,
        "name": "客流分析－商圈－月均小时级",
        "group": "客流分析",
        "scope": "aoi",
        "granularity": "hourly",
        "mvp": True,
        "tool": "amap_gapi_month_hour_aoi_flow_insight",
        "params": ["ds", "aoiId", "dayType", "hours", "profile"],
        "constraints": [
            "hours: 0–23，英文逗号分隔，最多 24 个（一次可查多小时）",
            "profile: 必填，本能力仅 10 个标签",
            "dayType: allday / weekday / weekend / holiday",
        ],
    },
    {
        "id": "flow_wkt_daily",
        "index": 8,
        "name": "客流分析－自定义围栏－月均天级",
        "group": "客流分析",
        "scope": "fence",
        "granularity": "daily",
        "mvp": True,
        "tool": "amap_gapi_month_wkt_flow_insight",
        "params": ["ds", "type", "xy", "radius", "wkt", "dayType", "profile", "poiDetail", "tgi"],
        "constraints": [
            "围栏口径同常驻分析－自定义围栏（0.1–5 公里 / 0.005–80 平方公里）",
            "dayType: allday / weekday / weekend / holiday",
            "profile: 最多 20 项",
            "网格内去重、网格间不去重，不解读为精确人数",
        ],
    },
    {
        "id": "flow_wkt_hourly",
        "index": 9,
        "name": "客流分析－自定义围栏－月均小时级",
        "group": "客流分析",
        "scope": "fence",
        "granularity": "hourly",
        "mvp": True,
        "tool": "amap_gapi_month_hour_wkt_flow_insight",
        "params": ["ds", "type", "xy", "radius", "wkt", "dayType", "hours", "profile"],
        "constraints": [
            "hours: 0–23，英文逗号分隔（参数名为 hours，不是 hour）",
            "profile: 本期仅支持 uv",
            "围栏口径同常驻分析－自定义围栏",
        ],
    },
    {
        "id": "poi_count_region",
        "index": 14,
        "name": "点位数量－区域－月级",
        "group": "点位",
        "scope": "circle/aoi/wkt/adcode",
        "granularity": "month",
        "mvp": True,
        "tool": "amap_gapi_poi_query_category_brand_cnt",
        "params": ["ds", "type", "typeInfo", "brandOrCategory", "code"],
        "constraints": [
            "circle: typeInfo=经度,纬度,半径（半径 0.1–3 公里）",
            "wkt: typeInfo=首尾闭合坐标串（面积 0.005–30 平方公里）",
            "aoi: typeInfo=aoiId；adcode: 城市或区县编码（category 模式不支持 adcode）",
            "code: 最多 10 个，英文逗号分隔；分类为 2–6 位数字，品牌为大写字母或数字",
            "返回 data.count 数组（每项 code + total）；count 是点位记录数，可能包含商场分区",
        ],
    },
    {
        "id": "poi_detail_region",
        "index": 15,
        "name": "点位明细－区域－月级",
        "group": "点位",
        "scope": "circle/aoi/wkt/adcode",
        "granularity": "month",
        "mvp": True,
        "tool": "amap_gapi_poi_query_category_brand_info",
        "params": ["ds", "type", "typeInfo", "brandOrCategory", "code", "fields"],
        "constraints": [
            "区域与 code 口径同「点位数量」",
            "fields: 必填，可选 poi_id/poi_name/poi_addr/adcode/category_ids_6/category_ids_2/category_ids_4/category_names/brand_codes/brand_names/lng_lat",
            "返回 data.info（按代码分组的点位数组）；poiDetail 类明细上限 200 条",
        ],
    },
    {
        "id": "reach_walk",
        "index": 16,
        "name": "步行可达圈",
        "group": "可达圈",
        "scope": "center",
        "granularity": "none",
        "mvp": True,
        "tool": "amap_gapi_site_reachable_walk",
        "params": ["xy", "typeInfo"],
        "constraints": [
            "xy: 中心点「经度,纬度」字符串",
            "typeInfo: 步行时长 1–30 分钟（integer）",
            "首次查询可能返回 notice「准备中」，约 1 秒后重试；不按月份统计",
            "返回 data.indexData.query.area（平方公里）与 wkt",
        ],
    },
    # ---- 可选（非 MVP 硬验收，保留扩展位）----
    {
        "id": "resident_adcode_month",
        "index": 1,
        "name": "常驻分析－行政区－月级",
        "group": "常驻分析",
        "scope": "adcode",
        "granularity": "month",
        "mvp": False,
        "tool": "amap_gapi_month_adcode_pmnt_insight",
        "params": ["ds", "adcode", "statsType", "profile"],
        "constraints": ["adcode 为省/市/区县编码", "profile 必填"],
    },
    {
        "id": "flow_adcode_daily",
        "index": 3,
        "name": "客流分析－行政区－月均天级",
        "group": "客流分析",
        "scope": "adcode",
        "granularity": "daily",
        "mvp": False,
        "tool": "amap_gapi_month_adcode_flow_insight",
        "params": ["ds", "adcode", "dayType", "profile"],
        "constraints": ["dayType: allday / weekday / weekend / holiday"],
    },
    {
        "id": "flow_adcode_hourly",
        "index": 5,
        "name": "客流分析－行政区－月均小时级",
        "group": "客流分析",
        "scope": "adcode",
        "granularity": "hourly",
        "mvp": False,
        "tool": "amap_gapi_month_hour_adcode_flow_insight",
        "params": ["ds", "adcode", "dayType", "hours", "profile"],
        "constraints": ["hours: 0–23，最多 24 个"],
    },
    {
        "id": "car_flow_wkt",
        "index": 10,
        "name": "车流分析－自定义围栏－月均天级",
        "group": "车流分析",
        "scope": "fence",
        "granularity": "daily",
        "mvp": False,
        "tool": "amap_gapi_month_car_flow_uv",
        "params": ["ds", "type", "xy", "radius", "wkt", "locType"],
        "constraints": ["日期类型参数名为 locType", "结果为 data.query 数值，无数据可能为 null，不转换为 0"],
    },
    {
        "id": "heat_resident_grid",
        "index": 11,
        "name": "常驻热力－网格－月级",
        "group": "热力分析",
        "scope": "circle/aoi/wkt/adcode",
        "granularity": "month",
        "mvp": False,
        "tool": "amap_gapi_month_pmnt_heat",
        "params": ["ds", "type", "typeInfo", "labType", "scale"],
        "constraints": ["scale: 100/500/1000 米（adcode 仅 1000）", "labType: work/home/permanent/active", "ds 为整数 yyyyMM"],
    },
    {
        "id": "heat_flow_grid_daily",
        "index": 12,
        "name": "客流热力－网格－月均天级",
        "group": "热力分析",
        "scope": "circle/aoi/wkt/adcode",
        "granularity": "daily",
        "mvp": False,
        "tool": "amap_gapi_month_flow_heat",
        "params": ["ds", "type", "typeInfo", "locType", "scale"],
        "constraints": ["scale: 100/500/1000 米（adcode 仅 1000）", "ds 为整数 yyyyMM"],
    },
    {
        "id": "heat_flow_grid_hourly",
        "index": 13,
        "name": "客流热力－网格－月均小时级",
        "group": "热力分析",
        "scope": "circle/aoi/wkt/adcode",
        "granularity": "hourly",
        "mvp": False,
        "tool": "amap_gapi_month_hour_flow_heat",
        "params": ["ds", "type", "typeInfo", "locType", "scale", "hours", "cnt"],
        "constraints": ["hours 必填", "cnt 仅行政区生效（默认 20000，不是最大值）"],
    },
    {
        "id": "reach_drive_ride",
        "index": 17,
        "name": "驾车/骑行可达圈",
        "group": "可达圈",
        "scope": "center",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_gapi_site_reachable_drive_ride",
        "params": ["x", "y", "mode", "type", "radius", "timeType", "interval", "speed"],
        "constraints": [
            "mode: 1 驾车 / 2 自行车 / 3 电动车",
            "type: 0 等时起点 / 1 等距起点 / 2 等时终点 / 3 等距终点",
            "驾车上限 120 分钟 / 100 公里；骑行可设 speed（默认自行车 12、电动车 15 km/h）",
            "返回 data.area 与 data.wkt（不沿用步行接口的 indexData 层级）",
        ],
    },
    # ---- 网关附带工具（非 17 项能力，但用于输入解析）----
    {
        "id": "place_text_search",
        "index": None,
        "name": "POI 关键字搜索（候选点解析）",
        "group": "输入解析",
        "scope": "keyword",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_v3_place_text",
        "params": ["keywords", "city", "citylimit"],
        "constraints": [
            "keywords 必填，单个关键字",
            "返回标准高德 v3 pois 数组（含 id/name/address/location/typecode/cityname/adname）",
            "**不返回 aoiId**：本项目无法用工具链反查商圈 aoiId，商圈类能力统一走围栏形态",
        ],
    },
    {
        "id": "geocode_convert",
        "index": None,
        "name": "地址坐标互转",
        "group": "输入解析",
        "scope": "address/coord",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_aggregator_geocode_convert",
        "params": ["convert_direction", "address", "city", "location", "radius"],
        "constraints": ["convert_direction: address_to_coord / coord_to_address", "address ≤100 字符"],
    },
    {
        "id": "district_query",
        "index": None,
        "name": "行政区查询",
        "group": "输入解析",
        "scope": "adcode",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_v3_config_district",
        "params": ["keywords", "filter", "subdistrict"],
        "constraints": ["keywords 必填（行政区名称 / citycode / adcode）"],
    },
    {
        "id": "place_detail",
        "index": None,
        "name": "POI 详情查询",
        "group": "输入解析",
        "scope": "poi_id",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_v3_place_detail",
        "params": ["id"],
        "constraints": ["按 POI ID 查询详情"],
    },
    {
        "id": "route_plan",
        "index": None,
        "name": "路线规划",
        "group": "其他（未接入）",
        "scope": "origin/destination",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_aggregator_route_plan",
        "params": ["travel_mode", "origin", "destination"],
        "constraints": ["超出选址 MVP 范围，保留扩展位"],
    },
    {
        "id": "local_weather",
        "index": None,
        "name": "本地天气查询",
        "group": "其他（未接入）",
        "scope": "city",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_aggregator_local_weather_query",
        "params": ["city", "query_type"],
        "constraints": ["超出选址 MVP 范围，保留扩展位"],
    },
    {
        "id": "ip_city_location",
        "index": None,
        "name": "IP 城市定位",
        "group": "其他（未接入）",
        "scope": "ip",
        "granularity": "none",
        "mvp": False,
        "tool": "amap_aggregator_ip_city_location",
        "params": ["ip"],
        "constraints": ["超出选址 MVP 范围，保留扩展位"],
    },
)

#: 工具名 → 能力（供 Provider 与测试查询）
TOOL_BY_CAPABILITY: dict[str, str] = {c["id"]: c["tool"] for c in CAPABILITIES}

#: 2026-12-29 只读探测捕获的真实返回结构（已裁剪为结构说明；数值为探测当次真实返回）
PROBE_RESPONSE_SHAPES: dict[str, Any] = {
    "amap_gapi_month_wkt_pmnt_insight": {
        "request": {
            "type": "circle",
            "xy": "104.0817,30.6570",
            "radius": "1",
            "ds": "202609",
            "statsType": "home",
            "profile": "uv,age,sex,consumption_level,dining_consum_level",
            "poiDetail": "false",
            "tgi": "false",
        },
        "response_excerpt": {
            "code": 0,
            "message": "请求成功",
            "detail": "",
            "data": {
                "chargeCnt": 2.5,
                "query": {
                    "uv": 95757,
                    "consumption_level": {"高": 0.099414, "低": 0.117429, "中高": 0.269068, "中": 0.51409},
                    "dining_consum_level": {
                        "400-499": 0.000152,
                        "500-": 0.001524,
                        "300-399": 0.001744,
                        "200-299": 0.006864,
                        "100-199": 0.038856,
                        "50-99": 0.391674,
                        "0-49": 0.559185,
                    },
                    "age": {
                        "≥65": 0.042451,
                        "60-64": 0.044767,
                        "55-59": 0.074019,
                        "19-24": 0.085923,
                        "50-54": 0.10662,
                        "45-49": 0.112293,
                        "30-34": 0.120633,
                        "40-44": 0.126183,
                        "25-29": 0.136861,
                        "35-39": 0.150251,
                    },
                    "sex": {"女": 0.459404, "男": 0.540596},
                },
                "tgi": None,
                "poiInfoDetail": None,
            },
        },
        "notes": [
            "MCP 结果包在 result.content[0].text 的一段 JSON 字符串里",
            "consumption_level 用中文档位键 高/中高/中/低；dining_consum_level 是价格段占比",
            "sex 用 女/男；uv 是相对指数，不是人数",
            "chargeCnt=2.5 积分（6 个画像标签 + 1 个围栏）",
        ],
    },
    "amap_gapi_poi_query_category_brand_cnt": {
        "request": {
            "type": "circle",
            "typeInfo": "104.0817,30.6570,1",
            "brandOrCategory": "category",
            "code": "050300",
            "ds": "202609",
        },
        "response_excerpt": {
            "code": 0,
            "message": "请求成功",
            "detail": "",
            "data": {"count": [{"code": "050300", "total": 155}], "chargeCnt": 0.5},
        },
        "notes": ["code=050300（快餐厅）在成都春熙路 1km 圆形、月份 202609 返回 155 条点位", "chargeCnt=0.5 积分"],
    },
    "amap_v3_place_text": {
        "request": {"keywords": "春熙路", "city": "成都", "citylimit": True},
        "response_excerpt": {
            "status": "1",
            "info": "OK",
            "infocode": "10000",
            "count": "100",
            "pois": [
                {
                    "id": "<poi_id>",
                    "name": "<poi_name>",
                    "type": "购物服务;特色商业街;特色商业街",
                    "typecode": "061000",
                    "address": "<address>",
                    "location": "104.077774,30.655544",
                    "pname": "四川省",
                    "cityname": "成都市",
                    "adname": "锦江区",
                    "keytag": "特色街区",
                }
            ],
        },
        "notes": [
            "返回标准高德 v3 POI 结构（含 keytag=商圈 的热点地名条目）",
            "响应里没有 aoiId 字段，无法直接得到商圈 AOI 标识",
        ],
    },
}

PROBE_META: dict[str, Any] = {
    "probed_at": "2026-12-29",
    "endpoint_auth": "Authorization: Bearer <AMAP_MCP_TOKEN>（token 只存在本地 .env，不入库）",
    "transport": "MCP Streamable HTTP（JSON-RPC 2.0 over POST；无状态，服务端不下发 Mcp-Session-Id）",
    "protocol_version": "2025-03-26",
    "server_info": {"name": "cloudmap-gateway-mcp", "version": "0.1.0-mvp"},
    "requests_used": 5,
    "request_breakdown": [
        "initialize（协议/服务端信息，不计积分）",
        "tools/list（24 个工具，不计积分）",
        "tools/call amap_v3_place_text（候选点解析冒烟，响应无 chargeCnt）",
        "tools/call amap_gapi_poi_query_category_brand_cnt（chargeCnt=0.5）",
        "tools/call amap_gapi_month_wkt_pmnt_insight（chargeCnt=2.5）",
    ],
    "credits_used_observed": 3.0,
    "credits_quota_total": 3000,
    "notes": [
        "真实调用严格限制在 ≤5 次请求内，全部只读；不使用任何写操作",
        "tools/list 共 24 个工具 = 17 项能力 + 7 个网关附带工具（POI 搜索/详情、行政区、地址坐标互转、路线规划、天气、IP 定位）",
        "网关未提供 aoiId 反查工具，因此商圈类能力在本项目里统一用自定义围栏（circle / wkt）形态调用",
        "重复探测请显式设置 RIA_REAL_MCP=1 并自行控制次数（见 ria/location/mcp_probe.py）",
    ],
}


def _trim_description(text: str, limit: int = 600) -> str:
    cleaned = " ".join((text or "").split())
    return cleaned if len(cleaned) <= limit else cleaned[:limit] + "…"


def _param_schema(prop: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"type": prop.get("type")}
    enum = prop.get("enum")
    if isinstance(enum, list):
        out["enum"] = enum[:80] if len(enum) > 80 else enum
        out["enum_size"] = len(enum)
    for key in ("pattern", "minimum", "maximum", "default"):
        if key in prop:
            out[key] = prop[key]
    out["description"] = _trim_description(str(prop.get("description") or ""), 420)
    return out


def build_registry(tools: list[dict[str, Any]], *, capability_index: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """把 ``tools/list`` 的真实返回与能力映射合并为 ``tool_registry.json`` 结构。"""
    capability_by_tool = {c["tool"]: c for c in CAPABILITIES}
    tool_entries: dict[str, Any] = {}
    for tool in tools:
        name = str(tool.get("name") or "")
        if not name:
            continue
        schema = tool.get("inputSchema") if isinstance(tool.get("inputSchema"), Mapping) else {}
        properties = schema.get("properties") if isinstance(schema.get("properties"), Mapping) else {}
        capability = capability_by_tool.get(name)
        title = _trim_description(str(tool.get("description") or "").split("###")[0], 80)
        tool_entries[name] = {
            "name": name,
            "title": title,
            "description": _trim_description(str(tool.get("description") or ""), 700),
            "capability_id": capability["id"] if capability else None,
            "capability_name": capability["name"] if capability else None,
            "mvp": bool(capability and capability.get("mvp")),
            "required": list(schema.get("required") or []),
            "properties": {key: _param_schema(value) for key, value in properties.items() if isinstance(value, Mapping)},
        }
    return {
        "meta": {
            "generated_by": "ria.location.registry.build_registry",
            "source": "云睿 MCP tools/list（2026-12-29 只读探测）+ 《云睿 MCP 核心能力介绍》HTML 参数口径",
            "probe": PROBE_META,
            "mvp_capabilities": [c["id"] for c in CAPABILITIES if c.get("mvp")],
            "tool_count": len(tool_entries),
        },
        "capabilities": list(capability_index if capability_index is not None else CAPABILITIES),
        "tools": tool_entries,
        "response_shapes": PROBE_RESPONSE_SHAPES,
    }


def load_registry(path: Optional[str | Path] = None) -> dict[str, Any]:
    resolved = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
    with resolved.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def capability(tool_or_id: str) -> Optional[dict[str, Any]]:
    """按工具名或能力 id 查能力元数据。"""
    for item in CAPABILITIES:
        if item["tool"] == tool_or_id or item["id"] == tool_or_id:
            return dict(item)
    return None


def mvp_capabilities() -> list[dict[str, Any]]:
    return [dict(c) for c in CAPABILITIES if c.get("mvp")]
