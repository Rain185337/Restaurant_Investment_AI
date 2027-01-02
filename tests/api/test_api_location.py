"""/api/v1/location/* 契约测试：示例点、解析、快照 display、MCP 不可用 503 与 P1-3 踩点预览。"""
from __future__ import annotations

from ria.ui import display, flows


def _samples(client) -> list[dict]:
    resp = client.get("/api/v1/location/samples")
    assert resp.status_code == 200
    return resp.json()["sites"]


def _snapshot(client, site: dict, **extra) -> dict:
    body = {"site": site, "month": "202609", **extra}
    resp = client.post("/api/v1/location/snapshot", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 示例候选点 / 解析
# ---------------------------------------------------------------------------


def test_samples_returns_offline_mock_sites(client):
    sites = _samples(client)
    assert len(sites) >= 2
    assert all(site["is_mock"] is True for site in sites)
    assert all(site["month"] == "202609" for site in sites)
    assert {site["type"] for site in sites} >= {"mall", "community"}
    assert all(site["wkt"] for site in sites)


def test_resolve_mock_returns_matched_sites_and_mode_label(client):
    resp = client.post(
        "/api/v1/location/resolve",
        json={"query": "成都春熙路", "city": "成都", "mode": "mock"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "mock"
    assert body["mode_label"] == flows.MOCK_MODE_LABEL
    assert body["sites"]
    assert body["sites"][0]["business_district"] == "春熙路"
    assert body["sites"][0]["is_mock"] is True


def test_resolve_defaults_to_env_provider_mode(client):
    resp = client.post("/api/v1/location/resolve", json={"query": ""})
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "mock"
    assert len(body["sites"]) >= 2
    assert all((site.get("extra") or {}).get("match") == "all" for site in body["sites"])


def test_resolve_store_type_filter_maps_to_chinese_keyword(client):
    resp = client.post(
        "/api/v1/location/resolve", json={"query": "", "store_type": "mall", "mode": "mock"}
    )
    assert resp.status_code == 200
    sites = resp.json()["sites"]
    assert sites
    assert {site["type"] for site in sites} == {"mall"}


def test_resolve_mcp_unavailable_returns_503_with_mock_hint(client):
    resp = client.post(
        "/api/v1/location/resolve",
        json={"query": "成都春熙路", "city": "成都", "mode": "mcp"},
    )
    assert resp.status_code == 503
    error = resp.json()["error"]
    assert error["code"] == "UNAVAILABLE"
    assert "mock" in error["hint"]
    assert "示例数据" in error["hint"]
    assert "MCP" in error["message"]


def test_resolve_unknown_mode_returns_422(client):
    resp = client.post("/api/v1/location/resolve", json={"query": "成都", "mode": "satellite"})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "位置数据模式" in error["message"]


# ---------------------------------------------------------------------------
# 位置快照 + 结构化 display
# ---------------------------------------------------------------------------


def test_snapshot_returns_raw_snapshot_and_structured_display(client):
    site = _samples(client)[0]
    body = _snapshot(client, site)
    snapshot = body["snapshot"]
    shown = body["display"]

    assert snapshot["site"]["id"] == site["id"]
    assert snapshot["is_mock"] is True
    assert snapshot["month"] == "202609"
    assert snapshot["sources"]
    assert "field_audit_preview" not in body

    # 固定合规文案
    assert shown["badge"] == display.MOCK_BADGE
    assert "指数不是人数" in shown["index_note"]
    assert shown["month"] == "202609"

    # 点位摘要表
    summary = {row["label"]: row["value"] for row in shown["site_summary"]}
    assert summary["点位名称"] == site["name"]
    assert summary["数据性质"] == display.MOCK_BADGE

    # 客群画像：指数 + 年龄/性别/消费/餐饮消费/餐饮偏好/TGI
    demographics = shown["demographics"]
    assert demographics["stats_type"] == "home"
    assert demographics["stats_type_label"] == "常驻客群"
    assert demographics["uv_index_home"] == snapshot["demographics"]["uv_index"]
    assert demographics["uv_visitor"] == snapshot["visitor_profile"]["uv_index"]
    metric_labels = [row["label"] for row in demographics["metrics"]]
    assert any("uv_index" in label for label in metric_labels)
    assert all(row["value"] for row in demographics["metrics"])
    assert demographics["age"], "缺少年龄分布"
    assert all(set(item) == {"name", "value"} for item in demographics["age"])
    assert {item["name"] for item in demographics["gender"]} == {"女", "男"}
    assert demographics["consumption"]
    assert demographics["dining_consumption"][0]["name"].endswith("元/人")
    assert demographics["dining_preference"], "缺少餐饮偏好"
    assert demographics["tgi"] == []
    assert demographics["visit_age"]

    # 日型 / 小时客流
    daily = {item["day_type"]: item for item in shown["daily_traffic"]}
    assert set(daily) == {"workday", "weekend", "holiday"}
    assert daily["workday"]["label"] == "工作日"
    assert daily["weekend"]["value"] == snapshot["daily_traffic"]["weekend"]
    hours = shown["hourly_traffic"]
    assert hours
    assert [item["hour"] for item in hours] == sorted(item["hour"] for item in hours)
    assert all(isinstance(item["hour"], int) for item in hours)

    # 竞争供给（含商场分区口径提示）
    competition = shown["competition"]
    assert competition["count"] == snapshot["competition"]["count"]
    assert competition["density_per_km2"] == snapshot["competition"]["density_per_km2"]
    assert "商场分区" in competition["note"]
    assert any(row["label"] == "同类点位数量" for row in competition["rows"])
    assert competition["items_truncated"] is False

    # 可达圈
    reach_rows = shown["reach"]["rows"]
    assert {row["mode"] for row in reach_rows} == {"walk", "bike"}
    walk = next(row for row in reach_rows if row["mode"] == "walk")
    assert walk["label"] == "步行"
    assert walk["entries"][0]["label"].endswith("分钟")
    assert walk["entries"][0]["value"].endswith("km²")

    # 数据来源
    sources = shown["sources"]
    assert len(sources) == len(snapshot["sources"])
    assert all(item["kind_label"] for item in sources)
    assert all(item["source_label"] for item in sources)
    assert [item["month_text"] for item in sources] == [
        str(src["month"]) if src.get("month") else "—" for src in snapshot["sources"]
    ]
    assert any(item["month_text"] == "202609" for item in sources)
    assert all(item["month_text"] for item in sources)


def test_snapshot_defaults_month_from_site_and_env(client):
    site = _samples(client)[0]
    site = {**site, "month": None}
    resp = client.post("/api/v1/location/snapshot", json={"site": site})
    assert resp.status_code == 200
    assert resp.json()["snapshot"]["month"] == "202609"


def test_snapshot_invalid_month_returns_422(client):
    site = _samples(client)[0]
    resp = client.post("/api/v1/location/snapshot", json={"site": site, "month": "2026-13"})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "统计月份" in error["message"]


def test_snapshot_without_site_id_returns_422(client):
    resp = client.post("/api/v1/location/snapshot", json={"site": {"name": "无 id 点位"}})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "点位定义缺少 id" in error["message"]


def test_snapshot_mcp_unavailable_returns_503(client):
    site = _samples(client)[0]
    resp = client.post(
        "/api/v1/location/snapshot", json={"site": site, "month": "202609", "mode": "mcp"}
    )
    assert resp.status_code == 503
    error = resp.json()["error"]
    assert error["code"] == "UNAVAILABLE"
    assert "示例数据" in error["hint"]


def test_snapshot_passes_through_field_audit_preview(client):
    site = _samples(client)[0]
    audit = {
        "property_checks": {"fire_safety": "fail_blocking", "power_capacity": "pass"},
        "micro_exposure": {"visibility_cone": 5, "main_flow_side": 4},
        "mode": "footfall_funnel",
        "daily_effective_footfall": 8000,
    }
    body = _snapshot(client, site, field_audit=audit)
    preview = body["field_audit_preview"]
    assert preview["provided"] is True
    assert preview["property"]["blocked"] is True
    assert preview["property"]["blocking_count"] == 1
    assert preview["property"]["violations"][0]["key"] == "fire_safety"
    assert preview["daily_range"]["base"] > 0
    assert preview["warnings"]
    # 快照本身带上归一化后的 field_audit（供后续测算直接消费）
    normalized = body["snapshot"]["extra"]["field_audit"]
    assert normalized["property_checks"]["fire_safety"] == "fail_blocking"
    assert normalized["micro_exposure"]["visibility_cone"] == 5.0


# ---------------------------------------------------------------------------
# P1-3 实地踩点预览
# ---------------------------------------------------------------------------


def test_field_audit_preview_flags_non_remediable_blocker(client):
    resp = client.post(
        "/api/v1/location/field-audit/preview",
        json={
            "raw_audit": {
                "property_checks": {"fire_safety": "fail_blocking", "power_capacity": "pass"},
                "micro_exposure": {"visibility_cone": 5, "main_flow_side": 4},
            },
            "store_type": "community",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    normalized = body["normalized_audit"]
    assert normalized["property_checks"]["fire_safety"] == "fail_blocking"
    assert normalized["micro_exposure"] == {"visibility_cone": 5.0, "main_flow_side": 4.0}
    preview = body["preview"]
    assert preview["provided"] is True
    assert preview["property"]["blocked"] is True
    assert preview["property"]["violations"][0]["label"]
    # 商业曝光系数照常给出，但被一票否决拦截
    assert preview["exposure_factor"] > 1.0
    assert preview["micro_exposure"]["score"] > 3.0
    assert "snapshot_with_audit" not in body
    assert "params_with_audit" not in body


def test_field_audit_preview_passes_when_only_remediable_issues(client):
    resp = client.post(
        "/api/v1/location/field-audit/preview",
        json={
            "raw_audit": {
                "property_checks": {
                    "fire_safety": "pass",
                    "power_capacity": "pass",
                    "water_drainage": "fail_remediable",
                },
                "micro_exposure": {"visibility_cone": 3},
            },
            "store_type": "community",
        },
    )
    assert resp.status_code == 200
    preview = resp.json()["preview"]
    assert preview["property"]["blocked"] is False
    assert preview["property"]["blocking_count"] == 0
    assert preview["property"]["remediable"][0]["key"] == "water_drainage"
    assert preview["exposure_factor"] == 1.0


def test_field_audit_preview_applies_audit_to_snapshot_and_params(client):
    site = _samples(client)[0]
    snapshot = _snapshot(client, site)["snapshot"]
    params = {"monthly_rent": 12000.0, "employees": 3, "store_area": 40.0}
    resp = client.post(
        "/api/v1/location/field-audit/preview",
        json={
            "raw_audit": {
                "property_checks": {"fire_safety": "pass"},
                "micro_exposure": {"visibility_cone": 5},
                "mode": "footfall_funnel",
                "daily_effective_footfall": 8000,
            },
            "snapshot": snapshot,
            "params": params,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["preview"]["property"]["blocked"] is False
    assert body["preview"]["daily_range"]["unit"] == "人/日"
    assert body["preview"]["daily_meta"]["mode"] == "footfall_funnel"
    # 快照与参数的副本都带上 field_audit，且不改写原入参
    assert body["snapshot_with_audit"]["extra"]["field_audit"]["daily_effective_footfall"] == 8000.0
    assert body["params_with_audit"]["extras"]["field_audit"]["mode"] == "footfall_funnel"
    assert body["params_with_audit"]["monthly_rent"] == 12000.0
    assert "field_audit" not in (snapshot.get("extra") or {})


def test_field_audit_preview_empty_audit_returns_null_preview(client):
    resp = client.post("/api/v1/location/field-audit/preview", json={"raw_audit": {}})
    assert resp.status_code == 200
    body = resp.json()
    assert body["normalized_audit"] == {}
    assert body["preview"] is None


def test_field_audit_preview_invalid_params_returns_422(client):
    resp = client.post(
        "/api/v1/location/field-audit/preview",
        json={
            "raw_audit": {"property_checks": {"fire_safety": "pass"}},
            "params": {"employees": 3.5},
        },
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "employees" in error["message"]


def test_field_audit_preview_competitor_mode_requires_peer_orders(client):
    resp = client.post(
        "/api/v1/location/field-audit/preview",
        json={
            "raw_audit": {
                "property_checks": {"fire_safety": "pass"},
                "mode": "competitor_ticket",
            },
            "store_type": "community",
        },
    )
    assert resp.status_code == 200
    preview = resp.json()["preview"]
    # 未填竞价门店日单量时不给实地日客流区间，但仍给出物业诊断
    assert preview["property"]["blocked"] is False
    assert preview["daily_range"] is None
