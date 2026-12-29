"""位置数据参数前置校验单测（全部离线；越界一律报中文 RiaValidationError）。"""
from __future__ import annotations

import pytest

from ria.contracts import RiaValidationError
from ria.location import validation as v


def assert_chinese(exc_info: pytest.ExceptionInfo) -> str:
    message = str(exc_info.value)
    assert any("\u4e00" <= ch <= "\u9fff" for ch in message), f"错误消息应为中文：{message!r}"
    return message


# ---------------------------------------------------------------------------
# 月份
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("month", ["202609", "202501", "202612", 202609])
def test_validate_month_accepts_yyyymm(month):
    assert v.validate_month(month) == str(month)


@pytest.mark.parametrize("month", ["", "2026-09", "202613", "202600", "20260", "2026091", "abcdef", None, True])
def test_validate_month_rejects_invalid(month):
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_month(month)
    assert_chinese(exc_info)


# ---------------------------------------------------------------------------
# 半径 / 面积 / 围栏
# ---------------------------------------------------------------------------


def test_validate_radius_fence_bounds():
    assert v.validate_radius_km(0.1, scope="fence") == pytest.approx(0.1)
    assert v.validate_radius_km(5, scope="fence") == pytest.approx(5.0)
    for bad in (0, 0.05, 5.1, -1, "abc", float("nan")):
        with pytest.raises(RiaValidationError) as exc_info:
            v.validate_radius_km(bad, scope="fence")
        message = assert_chinese(exc_info)
        assert "半径" in message


def test_validate_radius_poi_max_three_km():
    assert v.validate_radius_km(3.0, scope="poi") == pytest.approx(3.0)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_radius_km(3.5, scope="poi")
    message = assert_chinese(exc_info)
    assert "3.0" in message and "半径" in message


def test_validate_radius_zero_rejected_with_chinese_message():
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_radius_m(0)
    message = assert_chinese(exc_info)
    assert "大于 0" in message


def test_validate_radius_m_unit_conversion():
    assert v.validate_radius_m(1000) == pytest.approx(1000.0)
    with pytest.raises(RiaValidationError):
        v.validate_radius_m(6000, scope="fence")


def test_wkt_circle_area_and_bounds():
    area = v.wkt_area_km2("CIRCLE(104.0817 30.6570, 1000)")
    assert area == pytest.approx(3.14159265, rel=1e-4)
    assert v.validate_wkt("CIRCLE(104.0817 30.6570, 1000)", scope="fence") == pytest.approx(area)
    # 半径 100 米 → 面积 0.0314 km²，仍在 0.005–80 km² 内
    assert v.validate_wkt("CIRCLE(104.0817 30.6570, 100)", scope="fence") == pytest.approx(0.0314159, rel=1e-3)
    # 半径 6000 米 → 面积 113 km² > 80 km²
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_wkt("CIRCLE(104.0817 30.6570, 6000)", scope="fence")
    assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.wkt_area_km2("CIRCLE(104.0817 30.6570, -5)")
    assert_chinese(exc_info)


def test_wkt_too_small_circle_rejected():
    # 半径 10 米 → 面积 0.000314 km² < 0.005 km²
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_wkt("CIRCLE(104.0817 30.6570, 10)", scope="fence")
    message = assert_chinese(exc_info)
    assert "面积" in message


def test_wkt_polygon_requires_closed_and_area_bounds():
    closed = "104.08 30.65,104.09 30.65,104.09 30.66,104.08 30.66,104.08 30.65"
    area = v.validate_wkt(closed, scope="fence")
    assert area > 0.5  # 约 0.96 km²
    assert v.validate_wkt(closed, scope="poi") == pytest.approx(area)

    unclosed = "104.08 30.65,104.09 30.65,104.09 30.66,104.08 30.66"
    with pytest.raises(RiaValidationError) as exc_info:
        v.wkt_area_km2(unclosed)
    assert "闭合" in assert_chinese(exc_info)

    with pytest.raises(RiaValidationError) as exc_info:
        v.wkt_area_km2("104.08 30.65,104.09 30.65")
    assert "4 个坐标点" in assert_chinese(exc_info)

    with pytest.raises(RiaValidationError) as exc_info:
        v.wkt_area_km2("")
    assert "不能为空" in assert_chinese(exc_info)


def test_wkt_polygon_area_over_poi_limit():
    # 0.2 度 × 0.2 度 ≈ 400 km²：超过围栏 80 km² 与点位 30 km² 上限
    big = "104.0 30.0,104.2 30.0,104.2 30.2,104.0 30.2,104.0 30.0"
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_wkt(big, scope="fence")
    assert "面积" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_wkt(big, scope="poi")
    assert "30" in assert_chinese(exc_info)


def test_validate_fence_circle_and_wkt():
    circle = v.validate_fence("circle", xy="104.0817,30.6570", radius_km=1.0)
    assert circle["type"] == "circle" and circle["xy"] == "104.0817,30.657" and circle["radius"] == 1.0
    wkt = v.validate_fence("wkt", wkt="CIRCLE(104.0817 30.6570, 1000)")
    assert wkt["type"] == "wkt" and wkt["area_km2"] > 0

    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_fence("polygon", xy="104,30", radius_km=1)
    assert "围栏类型" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_fence("circle", radius_km=1)
    assert "中心点" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_fence("circle", xy="104,30")
    assert "半径" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_fence("wkt")
    assert "坐标串" in assert_chinese(exc_info)


# ---------------------------------------------------------------------------
# 代码 / 时段 / 画像
# ---------------------------------------------------------------------------


def test_validate_codes_category():
    assert v.validate_codes("050300") == ["050300"]
    assert v.validate_codes(["050300", "050100", "050300"]) == ["050300", "050100"]
    assert v.validate_codes("05,050300") == ["05", "050300"]


@pytest.mark.parametrize("codes", [[], "", None, ["050300"] * 0, "abc", ["05030a"], "1234567", ["050300", "abc"]])
def test_validate_codes_invalid(codes):
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_codes(codes)
    assert_chinese(exc_info)


def test_validate_codes_empty_message_mentions_code():
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_codes("")
    message = assert_chinese(exc_info)
    assert "代码" in message and "不能为空" in message


def test_validate_codes_max_ten():
    codes = [f"0503{i:02d}" for i in range(10)]
    assert len(v.validate_codes(codes)) == 10
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_codes(codes + ["050310"])
    assert "10" in assert_chinese(exc_info)


def test_validate_brand_codes():
    assert v.validate_codes("B0H3JZ2J4F,ABC123", mode="brand") == ["B0H3JZ2J4F", "ABC123"]
    for bad in ("", "abc", "蜜雪冰城", "A B"):
        with pytest.raises(RiaValidationError) as exc_info:
            v.validate_codes(bad, mode="brand")
        assert_chinese(exc_info)


def test_validate_hours():
    assert v.validate_hours("17,18,19") == [17, 18, 19]
    assert v.validate_hours([19, 17, 18, 17]) == [17, 18, 19]
    assert v.validate_hours(list(range(24))) == list(range(24))


@pytest.mark.parametrize("hours", [None, "", [], "24", "-1", "17,a", "17.5", "25"])
def test_validate_hours_invalid(hours):
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_hours(hours)
    assert_chinese(exc_info)


def test_validate_day_type_and_stats_type():
    assert v.validate_day_type("weekend") == "weekend"
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_day_type("workday")
    assert "日期类型" in assert_chinese(exc_info)
    assert v.validate_stats_type("permanent") == "permanent"
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_stats_type("resident")
    assert "客群类型" in assert_chinese(exc_info)


def test_validate_profiles():
    assert v.validate_profiles("uv,age,sex") == ["uv", "age", "sex"]
    assert v.validate_profiles(["uv", "age", "uv"]) == ["uv", "age"]
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_profiles("")
    assert "画像标签" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_profiles([f"p{i}" for i in range(21)])
    assert "20" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_profiles("UV,Age")
    assert "格式非法" in assert_chinese(exc_info)


# ---------------------------------------------------------------------------
# 开关 / 可达圈 / 网格 / 条数上限
# ---------------------------------------------------------------------------


def test_validate_poi_detail_flag():
    assert v.validate_poi_detail(None) is False
    assert v.validate_poi_detail(True) is True
    assert v.validate_poi_detail("true") is True
    assert v.validate_poi_detail("FALSE") is False
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_detail("maybe")
    assert "poiDetail" in assert_chinese(exc_info)


def test_validate_poi_fields():
    assert v.validate_poi_fields(None) == list(v.DEFAULT_POI_FIELDS)
    assert v.validate_poi_fields("poi_name,lng_lat") == ["poi_name", "lng_lat"]
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_fields("poi_name,unknown_field")
    assert "字段非法" in assert_chinese(exc_info)


def test_validate_poi_detail_limit_two_hundred():
    assert v.validate_poi_detail_limit(200) == 200
    assert v.validate_poi_detail_limit(1) == 1
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_detail_limit(201)
    message = assert_chinese(exc_info)
    assert "200" in message
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_detail_limit(0)
    assert_chinese(exc_info)


def test_validate_walk_minutes():
    assert v.validate_walk_minutes(10) == 10
    assert v.validate_walk_minutes("30") == 30
    for bad in (0, 31, -5, None, "abc"):
        with pytest.raises(RiaValidationError) as exc_info:
            v.validate_walk_minutes(bad)
        assert "步行时长" in assert_chinese(exc_info)


def test_validate_drive_condition():
    cond = v.validate_drive_condition(mode="drive", radius=10, condition="time_origin")
    assert cond == {"mode": "drive", "mode_code": 1, "condition": "time_origin", "condition_code": 0, "radius": 10}
    bike = v.validate_drive_condition(mode="bike", radius=200, condition="dist_origin")
    assert bike["mode_code"] == 2 and bike["condition_code"] == 1

    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_drive_condition(mode="drive", radius=121, condition="time_origin")
    assert "120" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_drive_condition(mode="drive", radius=101, condition="dist_origin")
    assert "100" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_drive_condition(mode="drive", radius=0)
    assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_drive_condition(mode="plane", radius=10)
    assert "出行方式" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_drive_condition(mode="drive", radius=10, condition="unknown")
    assert "出行条件" in assert_chinese(exc_info)


def test_validate_grid_scale():
    assert v.validate_grid_scale(500) == 500
    assert v.validate_grid_scale(1000, region_type="adcode") == 1000
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_grid_scale(200)
    assert "网格尺度" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_grid_scale(500, region_type="adcode")
    assert "1000" in assert_chinese(exc_info)


def test_validate_poi_region_types():
    region = v.validate_poi_region("circle", xy="104.0817,30.657", radius_km=1.0)
    assert region["type"] == "circle" and region["typeInfo"] == "104.0817,30.657,1"
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_region("circle", xy="104.0817,30.657", radius_km=5.0)
    assert "3.0" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_region("adcode", adcode="510104", brand_or_category="category")
    assert "行政区" in assert_chinese(exc_info)
    assert v.validate_poi_region("adcode", adcode="510104", brand_or_category="brand")["typeInfo"] == "510104"
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_region("aoi")
    assert "aoiId" in assert_chinese(exc_info)
    with pytest.raises(RiaValidationError) as exc_info:
        v.validate_poi_region("adcode", adcode="5101", brand_or_category="brand")
    assert "6 位数字" in assert_chinese(exc_info)
