"""高德 REST 辅助（amap_service.py）单测：全部离线（mock `_request_json` 或 requests）。"""
from __future__ import annotations

from typing import Any

import pytest
import requests

import amap_service
from ria.contracts import RiaUnavailableError, RiaValidationError

SECRET_KEY = "unit-test-amap-key-000"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.delenv("AMAP_API_KEY", raising=False)
    monkeypatch.setattr(amap_service, "_load_dotenv_if_available", lambda: None)


def _with_key(monkeypatch) -> None:
    monkeypatch.setenv("AMAP_API_KEY", SECRET_KEY)


# ---------------------------------------------------------------------------
# 缺 Key：优雅降级 + 中文提示
# ---------------------------------------------------------------------------


def test_missing_api_key_reports_friendly_chinese_error():
    assert amap_service.is_configured() is False
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service.geocode_address("成都市春熙路")
    message = str(exc_info.value)
    assert "AMAP_API_KEY" in message
    assert "手工填写" in message and "内置示例候选点" in message
    with pytest.raises(RiaUnavailableError):
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮")
    with pytest.raises(RiaUnavailableError):
        amap_service.regeocode(104.0817, 30.657)


def test_example_points_available_without_key():
    points = amap_service.example_points()
    assert len(points) == 2
    assert {p["type"] for p in points} == {"mall", "community"}
    for point in points:
        assert point["is_mock"] is True
        assert point["longitude"] and point["latitude"]
        assert "示例" in point["note"]


# ---------------------------------------------------------------------------
# 地理编码
# ---------------------------------------------------------------------------


def test_geocode_address_success_with_mocked_rest(monkeypatch):
    _with_key(monkeypatch)
    captured: dict[str, Any] = {}

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = dict(params)
        return {
            "status": "1",
            "info": "OK",
            "geocodes": [
                {
                    "location": "104.081700,30.657000",
                    "formatted_address": "四川省成都市锦江区春熙路",
                    "adcode": "510104",
                    "city": "成都市",
                    "district": "锦江区",
                    "level": "兴趣点",
                }
            ],
        }

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    result = amap_service.geocode_address("春熙路", city="成都")
    assert result["longitude"] == pytest.approx(104.0817)
    assert result["latitude"] == pytest.approx(30.657)
    assert result["formatted_address"].startswith("四川省成都市")
    assert result["adcode"] == "510104"
    assert result["district"] == "锦江区"
    assert captured["url"].endswith("/geocode/geo")
    assert captured["params"]["key"] == SECRET_KEY
    assert captured["params"]["city"] == "成都"


def test_geocode_rejects_empty_address(monkeypatch):
    _with_key(monkeypatch)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.geocode_address("   ")
    assert "地址不能为空" in str(exc_info.value)


def test_geocode_failure_message_is_chinese_and_hides_key(monkeypatch):
    _with_key(monkeypatch)
    monkeypatch.setattr(
        amap_service, "_request_json", lambda url, params, **kw: {"status": "0", "info": "INVALID_USER_KEY"}
    )
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service.geocode_address("春熙路")
    message = str(exc_info.value)
    assert "地址解析失败" in message and "INVALID_USER_KEY" in message
    assert SECRET_KEY not in message


def test_regeocode_success(monkeypatch):
    _with_key(monkeypatch)

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        assert url.endswith("/geocode/regeo")
        return {
            "status": "1",
            "regeocode": {
                "formatted_address": "四川省成都市锦江区春熙路街道",
                "addressComponent": {"adcode": "510104", "city": "成都市", "district": "锦江区", "township": "春熙路街道"},
            },
        }

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    result = amap_service.regeocode(104.0817, 30.657)
    assert result["adcode"] == "510104"
    assert result["formatted_address"].endswith("春熙路街道")


# ---------------------------------------------------------------------------
# 周边 POI：分页（修复旧实现只有 25 条的问题）
# ---------------------------------------------------------------------------


def _page_items(page: int, count: int) -> list[dict[str, Any]]:
    return [
        {
            "id": f"B{page:02d}{i:03d}",
            "name": f"示例餐厅{page}-{i}",
            "type": "餐饮服务;快餐厅;快餐厅",
            "typecode": "050300",
            "address": f"示例路 {page}-{i} 号",
            "location": "104.0820,30.6572",
            "distance": str(100 + i),
            "pname": "四川省",
            "cityname": "成都市",
            "adname": "锦江区",
            "biz_ext": {"rating": "4.5"},
        }
        for i in range(count)
    ]


def test_search_nearby_poi_paginates_beyond_first_25(monkeypatch):
    _with_key(monkeypatch)
    pages_requested: list[int] = []
    pages = {1: 25, 2: 25, 3: 10}

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        pages_requested.append(int(params["page"]))
        assert params["offset"] == amap_service.PAGE_SIZE == 25
        return {"status": "1", "info": "OK", "pois": _page_items(int(params["page"]), pages[int(params["page"])])}

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    results = amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000)
    assert len(results) == 60  # 旧实现只有 25 条
    assert pages_requested == [1, 2, 3]  # 第 3 页不足 25 条 → 提前结束
    assert results[0]["name"] == "示例餐厅1-0"
    assert results[0]["distance"] == "100" and results[0]["distance_m"] == 100.0
    assert results[0]["longitude"] == pytest.approx(104.082)
    assert results[0]["typecode"] == "050300"
    assert results[-1]["name"] == "示例餐厅3-9"


def test_search_nearby_poi_respects_max_pages(monkeypatch):
    _with_key(monkeypatch)
    pages_requested: list[int] = []

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        pages_requested.append(int(params["page"]))
        return {"status": "1", "info": "OK", "pois": _page_items(int(params["page"]), 25)}

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    results = amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000, max_pages=2)
    assert len(results) == 50
    assert pages_requested == [1, 2]


def test_search_nearby_poi_dedupes_by_poi_id(monkeypatch):
    _with_key(monkeypatch)

    duplicate = _page_items(1, 1)[0]

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        page = int(params["page"])
        if page == 1:
            return {"status": "1", "info": "OK", "pois": [duplicate, duplicate]}
        return {"status": "1", "info": "OK", "pois": []}

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    results = amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000)
    assert len(results) == 1


def test_search_nearby_poi_validates_radius_pages_and_keyword(monkeypatch):
    _with_key(monkeypatch)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 0)
    assert "搜索半径" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 60000)
    assert "50000" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000, max_pages=0)
    assert "max_pages" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000, max_pages=101)
    assert "100" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, keyword="", types=None)
    assert "关键词" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.search_nearby_poi(200, 30.657, "餐饮", 1000)
    assert "经度" in str(exc_info.value)


def test_search_nearby_poi_accepts_types_filter(monkeypatch):
    _with_key(monkeypatch)
    captured: dict[str, Any] = {}

    def fake_request(url: str, params: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        captured.update(params)
        return {"status": "1", "info": "OK", "pois": []}

    monkeypatch.setattr(amap_service, "_request_json", fake_request)
    assert amap_service.search_nearby_poi(104.0817, 30.657, "", 1000, types="050300") == []
    assert captured["types"] == "050300"
    assert "keywords" not in captured


def test_search_nearby_poi_failure_reports_page_and_info(monkeypatch):
    _with_key(monkeypatch)
    monkeypatch.setattr(
        amap_service, "_request_json", lambda url, params, **kw: {"status": "0", "info": "DAILY_QUERY_OVER_LIMIT"}
    )
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service.search_nearby_poi(104.0817, 30.657, "餐饮", 1000)
    message = str(exc_info.value)
    assert "周边 POI 搜索失败" in message and "DAILY_QUERY_OVER_LIMIT" in message
    assert SECRET_KEY not in message


# ---------------------------------------------------------------------------
# 分类统计
# ---------------------------------------------------------------------------


def test_poi_category_stats_levels():
    pois = [
        {"typecode": "050300", "type": "餐饮服务;快餐厅;快餐厅"},
        {"typecode": "050300", "type": "餐饮服务;快餐厅;快餐厅"},
        {"typecode": "050500", "type": "餐饮服务;咖啡厅;咖啡厅"},
        {"typecode": "060101", "type": "购物服务;商场;购物中心"},
    ]
    six = amap_service.poi_category_stats(pois, level=6)
    assert six[0] == {"code": "050300", "name": "快餐厅", "count": 2}
    assert {item["code"] for item in six} == {"050300", "050500", "060101"}

    four = amap_service.poi_category_stats(pois, level=4)
    assert {item["code"] for item in four} == {"0503", "0505", "0601"}

    two = amap_service.poi_category_stats(pois, level=2)
    assert two[0]["code"] == "05" and two[0]["count"] == 3
    assert {item["code"] for item in two} == {"05", "06"}

    with pytest.raises(RiaValidationError) as exc_info:
        amap_service.poi_category_stats(pois, level=3)
    assert "分类层级" in str(exc_info.value)


def test_poi_category_stats_falls_back_to_type_text():
    pois = [{"type": "餐饮服务;快餐厅;快餐厅"}]
    stats = amap_service.poi_category_stats(pois, level=6)
    assert stats == [{"code": "快餐厅", "name": "快餐厅", "count": 1}]


# ---------------------------------------------------------------------------
# 传输层错误映射（_request_json）
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload: Any = None, raise_json: bool = False):
        self.status_code = status_code
        self._payload = payload
        self._raise_json = raise_json

    def json(self) -> Any:
        if self._raise_json:
            raise ValueError("not json")
        return self._payload


def test_request_json_timeout_maps_to_chinese_error(monkeypatch):
    def _timeout(*args, **kwargs):
        raise requests.Timeout("read timed out")

    monkeypatch.setattr(requests, "get", _timeout)
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {"key": SECRET_KEY})
    message = str(exc_info.value)
    assert "超时" in message and SECRET_KEY not in message


def test_request_json_connection_error_maps_to_chinese_error(monkeypatch):
    def _fail(*args, **kwargs):
        raise requests.ConnectionError("dns failure")

    monkeypatch.setattr(requests, "get", _fail)
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {"key": SECRET_KEY})
    assert "网络不可用" in str(exc_info.value)


def test_request_json_http_status_and_json_errors(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **kw: _FakeResponse(403))
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {})
    assert "鉴权失败" in str(exc_info.value)

    monkeypatch.setattr(requests, "get", lambda *a, **kw: _FakeResponse(500))
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {})
    assert "异常状态码" in str(exc_info.value)

    monkeypatch.setattr(requests, "get", lambda *a, **kw: _FakeResponse(200, raise_json=True))
    with pytest.raises(RiaUnavailableError) as exc_info:
        amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {})
    assert "非 JSON" in str(exc_info.value)


def test_request_json_success_returns_dict(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **kw: _FakeResponse(200, {"status": "1"}))
    assert amap_service._request_json("https://restapi.amap.com/v3/geocode/geo", {}) == {"status": "1"}


def test_legacy_function_names_still_exist():
    assert callable(amap_service.geocode_address)
    assert callable(amap_service.search_nearby_poi)
