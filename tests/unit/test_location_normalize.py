"""归一化单测：把云睿 MCP 真实返回结构 → SiteSnapshot 规范键（全部离线）。"""
from __future__ import annotations

import json

from ria.contracts import COMPETITION_KEYS, DEMOGRAPHIC_KEYS
from ria.location import normalize as nz

# 2026-12-29 只读探测捕获的真实返回结构（amap_gapi_month_wkt_pmnt_insight）
WKT_PMNT_PAYLOAD = {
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
}

POI_COUNT_PAYLOAD = {
    "code": 0,
    "message": "请求成功",
    "detail": "",
    "data": {"count": [{"code": "050300", "total": 155}], "chargeCnt": 0.5},
}


def test_demographics_normalized_from_real_probe_shape():
    value = nz.normalize_demographics(nz.extract_query(WKT_PMNT_PAYLOAD), stats_type="home")
    for key in DEMOGRAPHIC_KEYS:
        assert key in value, f"缺少契约规范键：{key}"
    assert value["uv_index"] == 95757.0  # 相对指数，不是人数
    assert value["stats_type"] == "home"
    assert value["age_distribution"]["25-29"] == 0.136861
    assert value["gender_distribution"] == {"female": 0.459404, "male": 0.540596}
    assert value["consumption_level"]["high"] == 0.099414
    assert value["consumption_level"]["mid_high"] == 0.269068
    assert value["consumption_level"]["mid"] == 0.51409
    assert value["consumption_level"]["low"] == 0.117429
    assert value["consumption_level"]["mid_low"] == 0.0  # 缺失档补 0
    assert value["dining_consumption_level"]["0-49"] == 0.559185
    assert value["dining_consumption_level"]["500-"] == 0.001524
    assert value["dining_preference"] == {}
    assert value["tgi"] == {}
    assert value["raw_metrics"] == {}


def test_demographics_handles_english_keys_and_optional_payloads():
    query = {
        "uv": "1234",
        "age": {"age": {"19-24": "0.25", "25-29": "0.75"}},
        "sex": {"male": 0.4, "female": 0.6},
        "consumption_level": {"high": 0.2, "mid": 0.5, "low": 0.3},
        "dining_consum_level": {"高": 0.2, "中": 0.5, "低": 0.3},
        "store_m_food": {"快餐": 0.4, "火锅": 0.6},
        "resident_ratio": 0.42,
        "unknown_metric": {"x": 1},
    }
    value = nz.normalize_demographics(query, stats_type="home")
    assert value["uv_index"] == 1234.0
    assert value["age_distribution"] == {"19-24": 0.25, "25-29": 0.75}
    assert value["gender_distribution"] == {"male": 0.4, "female": 0.6}
    assert value["consumption_level"]["high"] == 0.2
    assert value["dining_consumption_level"] == {
        "high": 0.2,
        "mid_high": 0.0,
        "mid": 0.5,
        "mid_low": 0.0,
        "low": 0.3,
    }
    assert value["dining_preference"] == {"快餐": 0.4, "火锅": 0.6}
    assert value["resident_ratio"] == 0.42
    assert value["raw_metrics"] == {"unknown_metric": {"x": 1}}


def test_demographics_keeps_all_keys_even_when_query_empty():
    value = nz.normalize_demographics({}, stats_type="visit")
    for key in DEMOGRAPHIC_KEYS:
        assert key in value
    assert value["uv_index"] is None
    assert value["age_distribution"] == {}
    assert value["stats_type"] == "visit"


def test_normalize_tgi_list_and_dict():
    rows = [
        {"profile": "age", "item": "19-24", "label": "19–24岁", "value": 1.1695},
        {"profile": "age", "item": "40-44", "label": "40–44岁", "value": 1.1203},
    ]
    assert nz.normalize_tgi(rows) == {"age:19-24": 1.1695, "age:40-44": 1.1203}
    assert nz.normalize_tgi({"age:19-24": 1.1}) == {"age:19-24": 1.1}
    assert nz.normalize_tgi(None) == {}


def test_normalize_daily_traffic_from_named_dict_and_query():
    assert nz.normalize_daily_traffic({"workday": 10, "weekend": "20", "holiday": 30.5}) == {
        "workday": 10.0,
        "weekend": 20.0,
        "holiday": 30.5,
    }
    assert nz.normalize_daily_traffic({"工作日": 11, "周末": 22}) == {"workday": 11.0, "weekend": 22.0}
    assert nz.normalize_daily_traffic({"uv": 130159, "day_type": "weekend"}) == {"weekend": 130159.0}
    assert nz.normalize_daily_traffic({"uv": 130159}) == {}


def test_normalize_hourly_traffic_nested_and_sorted():
    query = {"19": {"uv": 23069}, "17": {"uv": 24951}, "18": {"uv": 25223}, "bad": {"uv": 1}}
    assert nz.normalize_hourly_traffic(query) == {"17": 24951.0, "18": 25223.0, "19": 23069.0}
    assert list(nz.normalize_hourly_traffic(query)) == ["17", "18", "19"]
    assert nz.normalize_hourly_traffic({"25": {"uv": 1}}) == {}


def test_normalize_poi_count_real_shape():
    result = nz.normalize_poi_count(POI_COUNT_PAYLOAD, codes=["050300"])
    assert result["counts"] == {"050300": 155}
    assert result["count"] == 155
    assert result["queried_count"] == 155
    assert result["charge_cnt"] == 0.5
    # 请求了不存在的代码时补 0，避免 KeyError
    assert nz.normalize_poi_count(POI_COUNT_PAYLOAD, codes=["050300", "050100"])["counts"] == {
        "050300": 155,
        "050100": 0,
    }


def test_normalize_poi_items_maps_fields_and_distance():
    payload = {
        "code": 0,
        "data": {
            "info": {
                "050300": [
                    {
                        "poi_id": "B001",
                        "poi_name": "示例快餐厅A",
                        "poi_addr": "示例路 1 号",
                        "brand_names": "示例品牌A",
                        "category_names": "快餐厅",
                        "lng_lat": "104.0827,30.6570",
                    }
                ]
            },
            "chargeCnt": 0.5,
        },
    }
    result = nz.normalize_poi_items(payload, center=(104.0817, 30.6570))
    assert result["items_truncated"] is False
    assert result["queried_count"] == 1
    item = result["items"][0]
    assert item["name"] == "示例快餐厅A"
    assert item["address"] == "示例路 1 号"
    assert item["brand"] == "示例品牌A"
    assert item["type"] == "快餐厅"
    assert item["category_code"] == "050300"
    assert 90 < item["distance_m"] < 110  # 约 96 米


def test_normalize_poi_items_truncates_at_200():
    rows = [{"poi_name": f"示例点位{i}", "lng_lat": "104.08,30.65"} for i in range(205)]
    payload = {"code": 0, "data": {"info": {"050300": rows}}}
    result = nz.normalize_poi_items(payload)
    assert len(result["items"]) == 200
    assert result["items_truncated"] is True
    assert result["queried_count"] == 205


def test_normalize_reach_walk_area_and_pending():
    done = {"code": 0, "data": {"indexData": {"query": {"area": 0.8185, "wkt": "104.0 30.6"}}}}
    result = nz.normalize_reach_walk(done, minutes=10)
    assert result["area_km2"] == 0.8185
    assert result["pending"] is False
    assert result["minutes"] == 10

    pending = {"code": 0, "data": {"indexData": {"query": {"notice": "结果准备中，请约 1 秒后重试"}}}}
    result_pending = nz.normalize_reach_walk(pending, minutes=15)
    assert result_pending["pending"] is True
    assert result_pending["area_km2"] is None
    assert "准备中" in result_pending["notice"]


def test_normalize_reach_drive_ride():
    payload = {"code": 0, "data": {"area": 3.81, "wkt": "x y,..."}}
    assert nz.normalize_reach_drive_ride(payload)["area_km2"] == 3.81


def test_build_competition_block_keys_and_density():
    block = nz.build_competition_block(
        category_code="050300",
        category_name="快餐厅",
        radius_m=1000,
        count=155,
        queried_count=155,
        items=[{"name": "示例"}],
        items_truncated=False,
    )
    for key in COMPETITION_KEYS:
        assert key in block
    assert block["density_per_km2"] == 49.34  # 155 / π ≈ 49.34
    empty = nz.build_competition_block(category_code="050300", radius_m=None, count=14)
    assert empty["density_per_km2"] is None
    assert empty["items"] == []


def test_build_reach_block_summary_and_sorting():
    reach = nz.build_reach_block(walk={"15": 1.77, "10": 0.79}, bike={"15": 5.9}, drive={"15": 42.0})
    assert list(reach["walk"]) == ["10", "15"]
    assert reach["summary"] == {"walk_area_km2": 0.79, "walk_minutes": 10}
    assert reach["bike"] == {"15": 5.9}
    assert nz.build_reach_block(walk=None) == {}


def test_payload_helpers():
    assert nz.is_success_payload({"code": 0}) is True
    assert nz.is_success_payload({"code": 10001, "message": "失败"}) is False
    assert nz.is_success_payload({"status": "1"}) is True
    assert nz.is_success_payload({"status": "0", "info": "INVALID_USER_KEY"}) is False
    assert nz.charge_credits(WKT_PMNT_PAYLOAD) == 2.5
    assert nz.charge_credits(POI_COUNT_PAYLOAD) == 0.5
    assert nz.payload_message({"code": 1, "message": "业务失败"}) == "业务失败"
    assert nz.unwrap_data(WKT_PMNT_PAYLOAD)["chargeCnt"] == 2.5


def test_normalize_place_text_reads_pois():
    payload = {
        "status": "1",
        "info": "OK",
        "pois": [
            {"id": "B001", "name": "示例商圈", "type": "地名地址信息;热点地名;热点地名", "location": "104.078,30.656", "keytag": "商圈"},
            {"id": "B002", "name": "示例商场", "type": "购物服务;购物中心;购物中心", "location": "104.081,30.657"},
        ],
    }
    pois = nz.normalize_place_text(payload)
    assert len(pois) == 2
    assert pois[0]["keytag"] == "商圈"
    assert nz.normalize_place_text({"pois": "not-a-list"}) == []


def test_normalize_is_json_serializable_for_cache():
    value = nz.normalize_demographics(nz.extract_query(WKT_PMNT_PAYLOAD), stats_type="home")
    blob = json.dumps(value, ensure_ascii=False)
    assert json.loads(blob)["uv_index"] == 95757.0
