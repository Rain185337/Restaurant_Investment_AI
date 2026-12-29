"""D4 回归：``McpLocationProvider`` 的积分累计（每次公开方法统计全部工具调用的 chargeCnt）。

背景（G2 复核缺陷 D4）：一次 ``fetch_snapshot`` 会依次调用多个工具（常驻 / 日客流 ×3 /
小时客流 / 点位数量 / 可达圈），旧实现只保留**最后一次**工具调用的 ``chargeCnt``，
若最后一次为 0/缺失就会把本次调用记成 0.0 积分，导致额度统计偏小、额度保护失效。

本文件全部用**离线注入 transport**，不访问网络；并验证：
- 多次工具调用 chargeCnt 求和（含 0 与缺失两种情形）；
- 嵌套能力调用（``fetch_snapshot`` → 能力方法）不清零外层累计；
- 缓存命中不重复计费；全 0 记 0.0（不私自换成估算值）；缺失时仍走估算。
"""
from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from ria.contracts import RiaUnavailableError, SiteSpec
from ria.location.cache import CachingLocationProvider, LocationStore
from ria.location.mcp_client import McpClient
from ria.location.provider import (
    TOOL_FLOW_FENCE_DAILY,
    TOOL_FLOW_FENCE_HOURLY,
    TOOL_PLACE_TEXT,
    TOOL_POI_COUNT,
    TOOL_POI_DETAIL,
    TOOL_REACH_WALK,
    TOOL_RESIDENT_FENCE,
    McpLocationProvider,
)

TOKEN = "unit-test-charge-token"

#: 各工具本次调用的 chargeCnt（None = 响应里不带 chargeCnt）
DEFAULT_CHARGES: dict[tuple[str, Optional[str]], Optional[float]] = {
    (TOOL_RESIDENT_FENCE, None): 2.5,
    (TOOL_FLOW_FENCE_DAILY, "weekday"): 0.5,
    (TOOL_FLOW_FENCE_DAILY, "weekend"): 1.0,
    (TOOL_FLOW_FENCE_DAILY, "holiday"): 0.0,
    (TOOL_FLOW_FENCE_HOURLY, None): 0.0,
    (TOOL_POI_COUNT, None): 0.0,
    (TOOL_REACH_WALK, None): 0.0,
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    monkeypatch.delenv("RIA_LOCATION_REACH_MODES", raising=False)


def _site() -> SiteSpec:
    return SiteSpec(
        id="charge-site",
        name="计费测试点位",
        type="mall",
        longitude=104.0817,
        latitude=30.657,
        radius_m=1000.0,
    )


class ChargedTransport:
    """离线 transport：按 (工具名, dayType) 返回可控 chargeCnt 的真实结构假载荷。"""

    def __init__(
        self,
        charges: Optional[dict[tuple[str, Optional[str]], Optional[float]]] = None,
        *,
        fail_on: Optional[tuple[str, Optional[str]]] = None,
        place_text_charge: Optional[float] = None,
    ) -> None:
        self.charges = dict(DEFAULT_CHARGES if charges is None else charges)
        self.fail_on = fail_on
        self.place_text_charge = place_text_charge
        self.tool_calls: list[tuple[str, dict[str, Any]]] = []

    def _charge(self, name: str, args: dict[str, Any]) -> Optional[float]:
        key = (name, args.get("dayType") if name == TOOL_FLOW_FENCE_DAILY else None)
        return self.charges.get(key, 0.0)

    def _body(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == TOOL_PLACE_TEXT:
            body: dict[str, Any] = {
                "status": "1",
                "info": "OK",
                "pois": [
                    {
                        "id": "B001",
                        "name": "示例商圈",
                        "type": "地名地址信息;热点地名;热点地名",
                        "typecode": "190700",
                        "address": "示例区",
                        "location": "104.078021,30.656609",
                        "cityname": "成都市",
                        "keytag": "商圈",
                    }
                ],
            }
            if self.place_text_charge is not None:
                body["data"] = {"chargeCnt": self.place_text_charge}
            return body

        data: dict[str, Any] = {}
        charge = self._charge(name, args)
        if charge is not None:
            data["chargeCnt"] = charge
        if name == TOOL_RESIDENT_FENCE:
            data["query"] = {"uv": 95757, "age": {"25-29": 0.14}, "sex": {"女": 0.46, "男": 0.54}}
        elif name == TOOL_FLOW_FENCE_DAILY:
            data["query"] = {"uv": 130159, "age": {"25-29": 0.2}, "sex": {"女": 0.49, "男": 0.51}}
        elif name == TOOL_FLOW_FENCE_HOURLY:
            hours = [h for h in str(args.get("hours", "")).split(",") if h]
            data["query"] = {h: {"uv": float(h) * 100} for h in hours}
        elif name == TOOL_POI_COUNT:
            data["count"] = [{"code": "050300", "total": 155}]
        elif name == TOOL_POI_DETAIL:
            data["info"] = {
                "050300": [
                    {
                        "poi_id": f"B{i:03d}",
                        "poi_name": f"示例快餐厅{i}",
                        "poi_addr": f"示例路 {i} 号",
                        "category_names": "快餐厅",
                        "lng_lat": "104.0820,30.6572",
                    }
                    for i in range(3)
                ]
            }
        elif name == TOOL_REACH_WALK:
            data["indexData"] = {"query": {"area": 0.8185, "wkt": "104.0 30.6,104.1 30.6,104.1 30.7"}}
        else:  # pragma: no cover - 未预期的工具
            raise AssertionError(f"ChargedTransport 未实现工具：{name}")
        return {"code": 0, "message": "请求成功", "data": data}

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        method = payload.get("method")
        req_id = payload.get("id")
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"protocolVersion": "2025-03-26", "serverInfo": {"name": "cloudmap-gateway-mcp"}},
            }
        if method == "tools/call":
            name = payload["params"]["name"]
            args = payload["params"]["arguments"]
            self.tool_calls.append((name, args))
            key = (name, args.get("dayType") if name == TOOL_FLOW_FENCE_DAILY else None)
            if self.fail_on is not None and key == self.fail_on:
                raise RiaUnavailableError("云睿 MCP 请求超时（>30 秒），请稍后重试或改用 mock 模式")
            body = self._body(name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": False, "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}]},
            }
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}}


def _provider(transport: ChargedTransport, tmp_path, **store_kwargs: Any) -> tuple[CachingLocationProvider, McpLocationProvider, LocationStore]:
    client = McpClient(url="https://mcp.example.invalid/mcp", token=TOKEN, transport=transport)
    inner = McpLocationProvider(client=client)
    store = LocationStore(path=tmp_path / "cache.json", **store_kwargs)
    return CachingLocationProvider(inner, store), inner, store


# ---------------------------------------------------------------------------
# fetch_snapshot：多次工具调用 chargeCnt 求和（2.5 + 0.5 + 1.0 + 0 + 0 + 0 + 0 = 4.0）
# ---------------------------------------------------------------------------


def test_fetch_snapshot_accumulates_all_tool_charges_into_quota(tmp_path):
    transport = ChargedTransport()
    provider, inner, store = _provider(transport, tmp_path)

    snapshot = provider.fetch_snapshot(_site(), "202609")

    assert snapshot.is_mock is False
    assert len(transport.tool_calls) == 7  # 常驻 1 + 日客流 3 + 小时 1 + 数量 1 + 步行 1
    assert inner.last_charge_cnt == 4.0
    status = store.quota_status()
    assert status["used_calls"] == 1  # 一次公开方法 = 一次调用计数
    assert status["used_credits"] == 4.0  # 旧实现会记成 0.0（最后一次工具为 0）
    assert status["by_tool"]["fetch_snapshot"]["calls"] == 1
    assert status["by_tool"]["fetch_snapshot"]["credits"] == 4.0
    assert status["by_provider"]["mcp"]["credits"] == 4.0


def test_cache_hit_does_not_add_credits_again(tmp_path):
    transport = ChargedTransport()
    provider, inner, store = _provider(transport, tmp_path)

    first = provider.fetch_snapshot(_site(), "202609")
    second = provider.fetch_snapshot(_site(), "202609")

    assert second.to_dict() == first.to_dict()
    assert len(transport.tool_calls) == 7  # 缓存命中不再调用底层
    status = store.quota_status()
    assert status["used_calls"] == 1
    assert status["used_credits"] == 4.0
    assert status["cache"]["hits"] == 1


def test_capability_charge_counts_are_per_public_method(tmp_path):
    transport = ChargedTransport()
    provider, inner, _ = _provider(transport, tmp_path)

    demo = provider.demographics_profile(_site(), "202609")
    assert demo.charge_cnt == 2.5
    assert inner.last_charge_cnt == 2.5

    weekday = inner.traffic_daily(_site(), "202609", day_type="weekday")
    assert weekday.charge_cnt == 0.5  # 每次公开方法重新累计，不累加上一次
    holiday = inner.traffic_daily(_site(), "202609", day_type="holiday")
    assert holiday.charge_cnt == 0.0  # 真实的 0 记 0.0（不是 None / 估算值）
    assert inner.last_charge_cnt == 0.0


def test_nested_scopes_do_not_reset_outer_total(tmp_path):
    transport = ChargedTransport()
    _, inner, _ = _provider(transport, tmp_path)

    inner.fetch_snapshot(_site(), "202609")
    assert inner.last_charge_cnt == 4.0  # 外层累计全部 7 次工具调用
    inner.demographics_profile(_site(), "202609")
    assert inner.last_charge_cnt == 2.5  # 新的公开方法入口重置
    inner.fetch_snapshot(_site(), "202609")
    assert inner.last_charge_cnt == 4.0  # 没有残留上一次的 2.5


# ---------------------------------------------------------------------------
# competition(with_detail=True)：数量 + 明细两次调用累计
# ---------------------------------------------------------------------------


def test_competition_with_detail_accumulates_two_tool_charges(tmp_path):
    charges = {(TOOL_POI_COUNT, None): 0.5, (TOOL_POI_DETAIL, None): 0.75}
    transport = ChargedTransport(charges)
    provider, inner, store = _provider(transport, tmp_path)

    result = provider.competition(_site(), "202609", code="050300", with_detail=True)

    assert [name for name, _args in transport.tool_calls] == [TOOL_POI_COUNT, TOOL_POI_DETAIL]
    assert result.charge_cnt == 1.25
    assert inner.last_charge_cnt == 1.25
    status = store.quota_status()
    assert status["used_credits"] == 1.25
    assert status["by_tool"]["competition"]["credits"] == 1.25

    # 不带明细时只累计一次调用
    provider.competition(_site(), "202609", code="050300", with_detail=False)
    assert store.quota_status()["used_credits"] == 1.75


# ---------------------------------------------------------------------------
# 全 0 / 缺失 / 中途失败
# ---------------------------------------------------------------------------


def test_all_zero_charges_record_zero_not_estimate(tmp_path):
    zeros = {key: 0.0 for key in DEFAULT_CHARGES}
    transport = ChargedTransport(zeros)
    provider, inner, store = _provider(transport, tmp_path)

    provider.fetch_snapshot(_site(), "202609")

    assert inner.last_charge_cnt == 0.0
    status = store.quota_status()
    assert status["used_credits"] == 0.0  # 不替换成估算值 2.5
    assert status["used_calls"] == 1
    assert status["credit_estimate_per_call"] == 2.5


def test_missing_charge_cnt_falls_back_to_estimate(tmp_path):
    # place_text 真实响应不带 chargeCnt → 记估算值（保持原有估算逻辑）
    transport = ChargedTransport()
    provider, inner, store = _provider(transport, tmp_path, credit_estimate=1.25)

    candidates = provider.resolve_sites("春熙路", city="成都")
    assert candidates and candidates[0].name == "示例商圈"
    assert inner.last_charge_cnt is None
    status = store.quota_status()
    assert status["used_credits"] == 1.25  # 估算值，而不是 0.0
    assert status["used_calls"] == 1


def test_resolve_sites_accumulates_charge_when_returned(tmp_path):
    # 若底层在 place_text 响应里返回 chargeCnt，resolve_sites 也要累计（并重置上一次残留）
    transport = ChargedTransport(place_text_charge=0.25)
    provider, inner, store = _provider(transport, tmp_path)

    provider.fetch_snapshot(_site(), "202609")
    assert store.quota_status()["used_credits"] == 4.0

    provider.resolve_sites("春熙路", city="成都")
    assert inner.last_charge_cnt == 0.25  # 没有残留 fetch_snapshot 的 4.0
    assert store.quota_status()["used_credits"] == 4.25


def test_failed_call_records_accumulated_charge_so_far(tmp_path):
    transport = ChargedTransport(fail_on=(TOOL_FLOW_FENCE_DAILY, "weekend"))
    provider, inner, store = _provider(transport, tmp_path)

    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(_site(), "202609")
    assert "超时" in str(exc_info.value)

    # 失败前已成功：常驻 2.5 + weekday 0.5 = 3.0（不是 0.0，也不是估算值）
    assert inner.last_charge_cnt == 3.0
    status = store.quota_status()
    assert status["used_calls"] == 1
    assert status["used_credits"] == 3.0
    assert store.entries == {}  # 失败不入缓存


def test_quota_guard_uses_accumulated_credits(tmp_path):
    transport = ChargedTransport()
    provider, _inner, store = _provider(transport, tmp_path, max_calls=10, max_credits=6.0)

    provider.fetch_snapshot(_site(), "202609")  # 用掉 4.0
    assert store.quota_status()["used_credits"] == 4.0
    # 再取另一个月份：预计 4.0 已超剩余 2.0 → 额度保护触发
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(_site(), "202608")
    assert "积分额度保护" in str(exc_info.value)
    assert store.quota_status()["used_credits"] == 4.0  # 被拦截的调用不计费
