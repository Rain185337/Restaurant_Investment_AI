"""云睿 MCP 客户端与 McpLocationProvider 单测（注入 Fake Transport，全程离线不联网）。"""
from __future__ import annotations

import json
from typing import Any

import pytest

from ria.contracts import RiaUnavailableError, RiaValidationError, SiteSpec
from ria.location.mcp_client import (
    PROTOCOL_VERSION,
    McpClient,
    parse_sse_body,
    parse_tool_result,
)
from ria.location.provider import (
    TOOL_FLOW_AOI_DAILY,
    TOOL_FLOW_AOI_HOURLY,
    TOOL_FLOW_FENCE_DAILY,
    TOOL_FLOW_FENCE_HOURLY,
    TOOL_PLACE_TEXT,
    TOOL_POI_COUNT,
    TOOL_POI_DETAIL,
    TOOL_REACH_DRIVE_RIDE,
    TOOL_REACH_WALK,
    TOOL_RESIDENT_AOI,
    TOOL_RESIDENT_FENCE,
    McpLocationProvider,
)

TOKEN = "unit-test-dummy-token"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    monkeypatch.delenv("RIA_LOCATION_REACH_MODES", raising=False)


# ---------------------------------------------------------------------------
# Fake MCP Transport：复刻 2026-12-29 探测到的真实返回结构
# ---------------------------------------------------------------------------


def _resident_query(args: dict[str, Any]) -> dict[str, Any]:
    return {
        "uv": 95757,
        "consumption_level": {"高": 0.099414, "低": 0.117429, "中高": 0.269068, "中": 0.51409},
        "dining_consum_level": {"0-49": 0.559185, "50-99": 0.391674, "100-199": 0.038856},
        "age": {"19-24": 0.085923, "25-29": 0.136861, "35-39": 0.150251},
        "sex": {"女": 0.459404, "男": 0.540596},
    }


def _tool_payload(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name in (TOOL_RESIDENT_FENCE, TOOL_RESIDENT_AOI):
        return {
            "code": 0,
            "message": "请求成功",
            "data": {"chargeCnt": 2.5, "query": _resident_query(args), "tgi": None, "poiInfoDetail": None},
        }
    if name in (TOOL_FLOW_FENCE_DAILY, TOOL_FLOW_AOI_DAILY):
        day_index = {"weekday": 1, "weekend": 2, "holiday": 3, "allday": 0}.get(str(args.get("dayType")), 0)
        return {
            "code": 0,
            "message": "请求成功",
            "data": {
                "chargeCnt": 1.0,
                "query": {
                    "uv": {0: 1000000, 1: 881000, 2: 1435011, 3: 1500000}[day_index],
                    "age": {"19-24": 0.124365, "25-29": 0.165631},
                    "sex": {"女": 0.443897, "男": 0.556103},
                },
            },
        }
    if name in (TOOL_FLOW_FENCE_HOURLY, TOOL_FLOW_AOI_HOURLY):
        hours = [h for h in str(args.get("hours", "")).split(",") if h]
        return {
            "code": 0,
            "message": "请求成功",
            "data": {"chargeCnt": 1.0, "query": {h: {"uv": float(h) * 1000} for h in hours}},
        }
    if name == TOOL_POI_COUNT:
        return {
            "code": 0,
            "message": "请求成功",
            "data": {"count": [{"code": "050300", "total": 155}], "chargeCnt": 0.5},
        }
    if name == TOOL_POI_DETAIL:
        rows = [
            {
                "poi_id": f"B{i:03d}",
                "poi_name": f"示例快餐厅{i}",
                "poi_addr": f"示例路 {i} 号",
                "brand_names": "示例品牌",
                "category_names": "快餐厅",
                "lng_lat": "104.0820,30.6572",
            }
            for i in range(205)
        ]
        return {"code": 0, "message": "请求成功", "data": {"info": {"050300": rows}, "chargeCnt": 0.5}}
    if name == TOOL_REACH_WALK:
        return {
            "code": 0,
            "message": "请求成功",
            "data": {"chargeCnt": 1.0, "indexData": {"query": {"area": 0.8185, "wkt": "104.0 30.6,104.1 30.6,104.1 30.7"}}},
        }
    if name == TOOL_REACH_DRIVE_RIDE:
        return {"code": 0, "message": "请求成功", "data": {"area": 3.81, "wkt": "104.0 30.6,104.2 30.6", "chargeCnt": 1.0}}
    if name == TOOL_PLACE_TEXT:
        return {
            "status": "1",
            "info": "OK",
            "count": "3",
            "pois": [
                {
                    "id": "B001",
                    "name": "示例商圈",
                    "type": "地名地址信息;热点地名;热点地名",
                    "typecode": "190700",
                    "address": "示例区",
                    "location": "104.078021,30.656609",
                    "cityname": "成都市",
                    "adname": "锦江区",
                    "keytag": "商圈",
                },
                {
                    "id": "B002",
                    "name": "示例购物中心",
                    "type": "购物服务;购物中心;购物中心",
                    "typecode": "060101",
                    "address": "示例路 1 号",
                    "location": "104.081,30.657",
                    "cityname": "成都市",
                    "adname": "锦江区",
                    "keytag": "购物中心",
                },
                {
                    "id": "B003",
                    "name": "示例住宅小区",
                    "type": "商务住宅;住宅区;住宅小区",
                    "typecode": "120302",
                    "address": "示例路 2 号",
                    "location": "104.102,30.669",
                    "cityname": "成都市",
                    "adname": "成华区",
                    "keytag": "住宅区",
                },
            ],
        }
    raise AssertionError(f"Fake transport 未实现工具：{name}")


class FakeTransport:
    """离线 JSON-RPC 传输层：记录请求并按工具名返回真实结构的假载荷。"""

    def __init__(self, *, pending_walk: bool = False, fail_first: bool = False, error: str | None = None):
        self.payloads: list[dict[str, Any]] = []
        self.tool_calls: list[tuple[str, dict[str, Any]]] = []
        self.pending_walk = pending_walk
        self.fail_first = fail_first
        self.error = error

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.payloads.append(payload)
        if self.fail_first and len(self.payloads) == 1:
            raise RiaUnavailableError("云睿 MCP 请求超时（>30 秒），请稍后重试或改用 mock 模式")
        if self.error:
            raise RiaUnavailableError(self.error)
        method = payload.get("method")
        req_id = payload.get("id")
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "cloudmap-gateway-mcp", "version": "0.1.0-mvp"},
                },
            }
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": TOOL_RESIDENT_FENCE,
                            "description": "常驻分析-自定义围栏-月级",
                            "inputSchema": {"type": "object", "required": ["statsType", "ds", "profile", "type"], "properties": {}},
                        }
                    ]
                },
            }
        if method == "tools/call":
            name = payload["params"]["name"]
            args = payload["params"]["arguments"]
            self.tool_calls.append((name, args))
            if name == TOOL_REACH_WALK and self.pending_walk:
                body = {"code": 0, "data": {"indexData": {"query": {"notice": "结果准备中，请约 1 秒后重试"}}}}
            else:
                body = _tool_payload(name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": False, "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}]},
            }
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}}


def _client(transport: FakeTransport, **kwargs: Any) -> McpClient:
    return McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=transport, **kwargs)


def _site(**overrides: Any) -> SiteSpec:
    base: dict[str, Any] = {
        "id": "test-site",
        "name": "测试点位",
        "type": "mall",
        "longitude": 104.0817,
        "latitude": 30.657,
        "radius_m": 1000.0,
    }
    base.update(overrides)
    return SiteSpec(**base)


# ---------------------------------------------------------------------------
# McpClient（纯函数 + offline transport）
# ---------------------------------------------------------------------------


def test_client_handshake_and_list_tools_offline():
    transport = FakeTransport()
    client = _client(transport)
    server = client.initialize()
    assert server["name"] == "cloudmap-gateway-mcp"
    assert client.protocol_version == PROTOCOL_VERSION
    tools = client.list_tools()
    assert tools[0]["name"] == TOOL_RESIDENT_FENCE
    assert client.initialize()["name"] == "cloudmap-gateway-mcp"  # 幂等
    assert client.call_count == 2
    assert transport.payloads[0]["method"] == "initialize"


def test_client_call_tool_parses_text_content_and_counts():
    transport = FakeTransport()
    client = _client(transport)
    payload = client.call_tool(TOOL_POI_COUNT, {"ds": "202609", "code": "050300"})
    assert payload["data"]["count"][0]["total"] == 155
    assert client.tool_call_count == 1
    assert client.call_count == 2  # initialize + tools/call
    assert client.last_retrieved_at


def test_client_missing_credentials_raises_chinese_message():
    client = McpClient(url="", token="", transport=FakeTransport())
    assert client.is_configured is False
    with pytest.raises(RiaUnavailableError) as exc_info:
        client.call_tool(TOOL_POI_COUNT, {})
    message = str(exc_info.value)
    assert "AMAP_MCP_URL" in message and "mock" in message
    with pytest.raises(RiaUnavailableError):
        client.initialize()


def test_client_retries_once_on_transport_failure():
    transport = FakeTransport(fail_first=True)
    client = _client(transport, max_retries=1)
    payload = client.call_tool(TOOL_POI_COUNT, {"ds": "202609"})
    assert payload["data"]["count"][0]["total"] == 155
    assert client.call_count == 3  # 失败的 initialize + 重试 initialize + tools/call

    failing = _client(FakeTransport(error="云睿 MCP 鉴权失败（HTTP 401）"), max_retries=0)
    with pytest.raises(RiaUnavailableError) as exc_info:
        failing.call_tool(TOOL_POI_COUNT, {})
    assert "鉴权失败" in str(exc_info.value)


def test_client_propagates_network_error_from_transport():
    client = _client(FakeTransport(error="云睿 MCP 网络不可用：ConnectionError"), max_retries=0)
    with pytest.raises(RiaUnavailableError) as exc_info:
        client.call_tool(TOOL_POI_COUNT, {})
    assert "网络不可用" in str(exc_info.value)


def test_client_jsonrpc_error_and_tool_error_and_redaction(monkeypatch):
    def rpc_error(payload: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32602, "message": "参数不合法"}}

    client = McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=rpc_error, handshake=False)
    with pytest.raises(RiaUnavailableError) as exc_info:
        client.call_tool(TOOL_POI_COUNT, {})
    assert "协议错误" in str(exc_info.value) and "参数不合法" in str(exc_info.value)

    def tool_error(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "result": {"isError": True, "content": [{"type": "text", "text": f"invalid params for {TOKEN}"}]},
        }

    client2 = McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=tool_error, handshake=False)
    with pytest.raises(RiaUnavailableError) as exc_info2:
        client2.call_tool(TOOL_POI_COUNT, {})
    message = str(exc_info2.value)
    assert "返回错误" in message
    assert TOKEN not in message and "***" in message  # token 被脱敏

    def business_error(payload: dict[str, Any]) -> dict[str, Any]:
        body = {"code": 10001, "message": "month out of range", "detail": ""}
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "result": {"isError": False, "content": [{"type": "text", "text": json.dumps(body)}]},
        }

    client3 = McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=business_error, handshake=False)
    with pytest.raises(RiaUnavailableError) as exc_info3:
        client3.call_tool(TOOL_POI_COUNT, {})
    assert "业务错误" in str(exc_info3.value) and "10001" in str(exc_info3.value)


def test_parse_tool_result_handles_structured_content_and_plain_text():
    assert parse_tool_result({"structuredContent": {"a": 1}}) == {"a": 1}
    assert parse_tool_result({"content": [{"type": "text", "text": '{"b": 2}'}]}) == {"b": 2}
    assert parse_tool_result({"content": [{"type": "text", "text": "not json"}]}) == {"text": "not json"}
    assert parse_tool_result({"content": []}) == {}
    with pytest.raises(RiaUnavailableError) as exc_info:
        parse_tool_result("not-a-mapping")  # type: ignore[arg-type]
    assert "结构异常" in str(exc_info.value)


def test_parse_sse_body_and_sse_transport():
    sse = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
    assert parse_sse_body(sse) == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
    with pytest.raises(RiaUnavailableError):
        parse_sse_body("data: not-json\n")


# ---------------------------------------------------------------------------
# McpLocationProvider（离线 end-to-end）
# ---------------------------------------------------------------------------


def test_provider_fetch_snapshot_offline_end_to_end():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    snapshot = provider.fetch_snapshot(_site(), "202609")

    assert snapshot.is_mock is False
    assert snapshot.month == "202609"
    assert snapshot.demographics["uv_index"] == 95757.0
    assert snapshot.demographics["consumption_level"]["mid_high"] == 0.269068
    assert snapshot.demographics["gender_distribution"] == {"female": 0.459404, "male": 0.540596}
    assert snapshot.visitor_profile["stats_type"] == "visit"
    assert snapshot.daily_traffic == {"workday": 881000.0, "weekend": 1435011.0, "holiday": 1500000.0}
    assert snapshot.hourly_traffic == {
        "8": 8000.0, "9": 9000.0, "11": 11000.0, "12": 12000.0, "14": 14000.0,
        "15": 15000.0, "17": 17000.0, "18": 18000.0, "19": 19000.0, "20": 20000.0,
        "21": 21000.0,
    }
    assert snapshot.competition["count"] == 155
    assert snapshot.competition["density_per_km2"] == 49.34
    assert snapshot.competition["category_code"] == "050300"
    assert snapshot.competition["items"] == [] and snapshot.competition["items_truncated"] is False
    assert snapshot.reach["walk"] == {"10": 0.8185}
    assert snapshot.reach["summary"] == {"walk_area_km2": 0.8185, "walk_minutes": 10}

    tools = [s.tool for s in snapshot.sources]
    assert tools == [
        TOOL_RESIDENT_FENCE,
        TOOL_FLOW_FENCE_DAILY,
        TOOL_FLOW_FENCE_DAILY,
        TOOL_FLOW_FENCE_DAILY,
        TOOL_FLOW_FENCE_HOURLY,
        TOOL_POI_COUNT,
        TOOL_REACH_WALK,
    ]
    assert all(s.is_mock is False and s.kind == "mcp" for s in snapshot.sources)
    assert snapshot.sources[0].params["profile"].startswith("uv,age,sex")
    assert set(snapshot.raw) == {
        TOOL_RESIDENT_FENCE,
        TOOL_FLOW_FENCE_DAILY,
        TOOL_FLOW_FENCE_HOURLY,
        TOOL_POI_COUNT,
        TOOL_REACH_WALK,
    }
    joined = " ".join(snapshot.warnings)
    assert "不是人数" in joined and "非实时" in joined


def test_provider_sends_documented_arguments():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    provider.fetch_snapshot(_site(), "202609")

    calls = dict((name, args) for name, args in transport.tool_calls)
    resident = calls[TOOL_RESIDENT_FENCE]
    assert resident["ds"] == "202609"
    assert resident["type"] == "circle"
    assert resident["xy"] == "104.0817,30.657"
    assert resident["radius"] == "1"
    assert resident["statsType"] == "home"
    assert resident["poiDetail"] == "false" and resident["tgi"] == "false"

    daily = [args for name, args in transport.tool_calls if name == TOOL_FLOW_FENCE_DAILY]
    assert {args["dayType"] for args in daily} == {"weekday", "weekend", "holiday"}

    hourly = calls[TOOL_FLOW_FENCE_HOURLY]
    assert hourly["hours"] == "8,9,11,12,14,15,17,18,19,20,21"  # P0-2 扩充代表时段（单次调用）
    assert hourly["profile"] == "uv"

    poi = calls[TOOL_POI_COUNT]
    assert poi["type"] == "circle" and poi["typeInfo"] == "104.0817,30.657,1"
    assert poi["brandOrCategory"] == "category" and poi["code"] == "050300"

    reach = calls[TOOL_REACH_WALK]
    assert reach["xy"] == "104.0817,30.657" and reach["typeInfo"] == 10
    assert transport.tool_calls and len(transport.tool_calls) == 7


def test_provider_aoi_site_uses_aoi_tools_and_warns_on_unsupported_switches():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    site = _site(aoi_id="AOI_123", longitude=None, latitude=None, wkt=None, radius_m=None)
    result = provider.demographics_profile(site, "202609", tgi=True, poi_detail=True)
    assert transport.tool_calls[0][0] == TOOL_RESIDENT_AOI
    assert transport.tool_calls[0][1]["aoiId"] == "AOI_123"
    assert any("不支持 tgi / poiDetail" in w for w in result.warnings)

    traffic = provider.traffic_daily(site, "202609", day_type="weekday")
    hourly = provider.traffic_hourly(site, "202609", hours=[11, 12])
    assert transport.tool_calls[1][0] == TOOL_FLOW_AOI_DAILY
    assert traffic.value["uv_index"] == 881000.0
    assert transport.tool_calls[2][0] == TOOL_FLOW_AOI_HOURLY
    assert hourly.value == {"11": 11000.0, "12": 12000.0}


def test_provider_wkt_polygon_site_passes_wkt_and_validates_area():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    wkt = "104.08 30.65,104.09 30.65,104.09 30.66,104.08 30.66,104.08 30.65"
    site = _site(wkt=wkt, longitude=None, latitude=None, radius_m=None)
    provider.demographics_profile(site, "202609")
    args = transport.tool_calls[0][1]
    assert args["type"] == "wkt" and args["wkt"] == wkt

    too_big = "104.0 30.0,104.5 30.0,104.5 30.5,104.0 30.5,104.0 30.0"
    with pytest.raises(RiaValidationError) as exc_info:
        provider.demographics_profile(_site(wkt=too_big, longitude=None, latitude=None, radius_m=None), "202609")
    assert "面积" in str(exc_info.value)


def test_provider_competition_detail_truncates_to_200_and_reports_sources():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    result = provider.competition(_site(), "202609", code="050300", with_detail=True)
    assert result.value["count"] == 155
    assert result.value["queried_count"] == 205
    assert len(result.value["items"]) == 200
    assert result.value["items_truncated"] is True
    assert [s.tool for s in result.sources] == [TOOL_POI_COUNT, TOOL_POI_DETAIL]
    assert any("200" in w and "截断" in w for w in result.warnings)
    assert transport.tool_calls[1][1]["fields"] == "poi_id,poi_name,poi_addr,category_names,lng_lat"
    # D4 修复：数量（0.5）+ 明细（0.5）两次工具调用的 chargeCnt 累计为 1.0
    assert result.charge_cnt == 1.0


def test_provider_competition_validates_code_and_radius():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    # 字典能识别的中文品类会被解析成代码（奶茶 → 050700），不报错
    with pytest.raises(RiaValidationError) as exc_info:
        provider.competition(_site(), "202609", code="螺蛳粉")
    assert "无法识别" in str(exc_info.value)
    with pytest.raises(RiaValidationError):
        provider.competition(_site(), "202609", code="05030a")
    with pytest.raises(RiaValidationError) as exc_info2:
        provider.competition(_site(radius_m=5000.0), "202609", code="050300")
    assert "3.0" in str(exc_info2.value)
    assert transport.tool_calls == []  # 参数校验失败不发起调用


def test_provider_reach_pending_notice_raises_chinese_error():
    transport = FakeTransport(pending_walk=True)
    provider = McpLocationProvider(client=_client(transport))
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.reach(_site(), minutes=10, mode="walk")
    message = str(exc_info.value)
    assert "准备中" in message and "重试" in message


def test_provider_reach_drive_ride_mode():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    result = provider.reach(_site(), minutes=10, mode="drive")
    assert result.value["area_km2"] == 3.81
    name, args = transport.tool_calls[0]
    assert name == TOOL_REACH_DRIVE_RIDE
    assert args == {"x": 104.0817, "y": 30.657, "mode": 1, "type": 0, "radius": 10}
    with pytest.raises(RiaValidationError):
        provider.reach(_site(), minutes=10, mode="subway")


def test_provider_reach_modes_env_extends_snapshot(monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_REACH_MODES", "walk,bike,drive")
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    snapshot = provider.fetch_snapshot(_site(), "202609")
    assert set(snapshot.reach) == {"walk", "bike", "drive", "summary"}
    assert snapshot.reach["drive"] == {"10": 3.81}
    assert snapshot.reach["bike"] == {"10": 3.81}
    assert transport.tool_calls[-2][0] == TOOL_REACH_DRIVE_RIDE


def test_provider_resolve_sites_via_place_text():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    candidates = provider.resolve_sites("春熙路", city="成都")

    assert len(candidates) == 3
    names = [c.name for c in candidates]
    assert names == ["示例商圈", "示例购物中心", "示例住宅小区"]
    assert [c.type for c in candidates] == ["street", "mall", "community"]
    first = candidates[0]
    assert first.longitude == 104.078021 and first.latitude == 30.656609
    assert first.business_district == "示例商圈"
    assert first.wkt == "CIRCLE(104.0780 30.6566, 1000)"
    assert first.is_mock is False
    assert first.source is not None and first.source.tool == TOOL_PLACE_TEXT
    assert first.extra["keytag"] == "商圈"
    args = transport.tool_calls[0][1]
    assert args == {"keywords": "春熙路", "city": "成都", "citylimit": True}


def test_provider_resolve_sites_empty_result_raises_chinese_error():
    def empty_pois(payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("method") == "initialize":
            return {"jsonrpc": "2.0", "id": payload["id"], "result": {"protocolVersion": PROTOCOL_VERSION, "serverInfo": {}}}
        body = {"status": "1", "info": "OK", "pois": []}
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "result": {"isError": False, "content": [{"type": "text", "text": json.dumps(body)}]},
        }

    provider = McpLocationProvider(
        client=McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=empty_pois)
    )
    with pytest.raises(RiaValidationError) as exc_info:
        provider.resolve_sites("不存在的地名")
    assert "未解析到候选点位" in str(exc_info.value)


def test_provider_fetch_snapshot_surfaces_transport_failure():
    provider = McpLocationProvider(client=_client(FakeTransport(error="云睿 MCP 鉴权失败（HTTP 401）")))
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(_site(), "202609")
    assert "鉴权失败" in str(exc_info.value)


def test_provider_snapshot_is_mock_false_and_not_penalized_by_example_site_flag():
    transport = FakeTransport()
    provider = McpLocationProvider(client=_client(transport))
    site = _site(is_mock=True)  # 示例候选点 + 真实数据
    snapshot = provider.fetch_snapshot(site, "202609")
    assert snapshot.is_mock is False
    assert any("is_mock" in w for w in snapshot.warnings)
