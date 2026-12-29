"""工具注册表 / 夹具 / 探测脚本门禁单测（离线，不联网）。"""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import pytest

from ria.contracts import DEMOGRAPHIC_KEYS
from ria.location import fixtures as fixture_loader
from ria.location import mcp_probe, registry

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCATION_DIR = REPO_ROOT / "ria" / "location"
EXPECTED_MVP_TOOLS = {
    "amap_gapi_month_aoi_pmnt_insight",
    "amap_gapi_month_wkt_pmnt_insight",
    "amap_gapi_month_aoi_flow_insight",
    "amap_gapi_month_hour_aoi_flow_insight",
    "amap_gapi_month_wkt_flow_insight",
    "amap_gapi_month_hour_wkt_flow_insight",
    "amap_gapi_poi_query_category_brand_cnt",
    "amap_gapi_poi_query_category_brand_info",
    "amap_gapi_site_reachable_walk",
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)


@pytest.fixture(scope="module")
def reg() -> dict:
    return registry.load_registry()


# ---------------------------------------------------------------------------
# registry：真实工具清单与能力映射
# ---------------------------------------------------------------------------


def test_registry_records_probe_facts(reg):
    meta = reg["meta"]
    probe = meta["probe"]
    assert probe["requests_used"] == 5  # ≤5 次真实调用
    assert probe["credits_used_observed"] == 3.0
    assert probe["protocol_version"] == "2025-03-26"
    assert probe["server_info"]["name"] == "cloudmap-gateway-mcp"
    assert "Authorization: Bearer" in probe["endpoint_auth"]
    assert len(probe["request_breakdown"]) == 5


def test_registry_has_24_real_tools_and_9_mvp(reg):
    assert reg["meta"]["tool_count"] == 24
    assert len(reg["tools"]) == 24
    mvp_tools = {name for name, tool in reg["tools"].items() if tool["mvp"]}
    assert mvp_tools == EXPECTED_MVP_TOOLS
    assert len(reg["meta"]["mvp_capabilities"]) == 9
    # 能力映射必须都落到真实存在的工具上
    for capability in reg["capabilities"]:
        assert capability["tool"] in reg["tools"], capability["tool"]
    assert len(reg["capabilities"]) == 17 + 7  # 17 项能力 + 7 个网关附带工具


def test_registry_param_structures_match_documented_constraints(reg):
    tools = reg["tools"]
    resident = tools["amap_gapi_month_wkt_pmnt_insight"]
    assert set(["statsType", "ds", "profile", "type"]).issubset(set(resident["required"]))
    assert {"ds", "xy", "radius", "wkt", "profile", "poiDetail", "tgi", "statsType"} <= set(resident["properties"])
    assert resident["properties"]["statsType"]["enum"] == ["home", "work", "permanent", "active"]
    assert "0.1—5" in resident["properties"]["radius"]["description"]
    assert "200" in resident["properties"]["poiDetail"]["description"]

    hourly = tools["amap_gapi_month_hour_wkt_flow_insight"]
    assert "hours" in hourly["required"]
    assert hourly["properties"]["hours"]["type"] == "string"

    poi_cnt = tools["amap_gapi_poi_query_category_brand_cnt"]
    assert {"type", "typeInfo", "brandOrCategory", "code", "ds"} == set(poi_cnt["required"])
    assert "2—6" in poi_cnt["properties"]["code"]["description"]
    assert "0.1—3" in poi_cnt["properties"]["typeInfo"]["description"]
    assert poi_cnt["properties"]["brandOrCategory"]["enum"] == ["brand", "category"]

    poi_detail = tools["amap_gapi_poi_query_category_brand_info"]
    assert "fields" in poi_detail["required"]

    walk = tools["amap_gapi_site_reachable_walk"]
    assert set(walk["required"]) == {"xy", "typeInfo"}
    assert "1—30" in walk["properties"]["typeInfo"]["description"]

    drive = tools["amap_gapi_site_reachable_drive_ride"]
    assert {"x", "y", "type", "radius", "mode"} == set(drive["required"])

    place = tools["amap_v3_place_text"]
    assert place["required"] == ["keywords"]
    assert place["mvp"] is False


def test_registry_response_shapes_carry_probe_evidence(reg):
    shapes = reg["response_shapes"]
    assert "amap_gapi_month_wkt_pmnt_insight" in shapes
    assert "amap_gapi_poi_query_category_brand_cnt" in shapes
    assert "amap_v3_place_text" in shapes

    wkt_shape = shapes["amap_gapi_month_wkt_pmnt_insight"]["response_excerpt"]
    assert wkt_shape["data"]["chargeCnt"] == 2.5
    assert wkt_shape["data"]["query"]["uv"] == 95757
    assert wkt_shape["data"]["query"]["sex"] == {"女": 0.459404, "男": 0.540596}

    poi_shape = shapes["amap_gapi_poi_query_category_brand_cnt"]["response_excerpt"]
    assert poi_shape["data"]["count"] == [{"code": "050300", "total": 155}]
    assert poi_shape["data"]["chargeCnt"] == 0.5

    place = shapes["amap_v3_place_text"]["response_excerpt"]
    assert place["status"] == "1"
    assert place["pois"][0]["typecode"] == "061000"


def test_registry_helpers():
    assert registry.capability("amap_gapi_month_wkt_pmnt_insight")["id"] == "resident_wkt_month"
    assert registry.capability("poi_count_region")["tool"] == "amap_gapi_poi_query_category_brand_cnt"
    assert registry.capability("not-a-tool") is None
    assert len(registry.mvp_capabilities()) == 9
    assert registry.TOOL_BY_CAPABILITY["reach_walk"] == "amap_gapi_site_reachable_walk"


def test_registry_build_from_tools_list_roundtrip():
    tools = [
        {
            "name": "amap_gapi_poi_query_category_brand_cnt",
            "description": "POI数量-区域-月级 ### 说明",
            "inputSchema": {
                "type": "object",
                "required": ["type", "code"],
                "properties": {"type": {"type": "string", "enum": ["circle", "aoi"], "description": "区域类型"}},
            },
        }
    ]
    built = registry.build_registry(tools)
    assert built["meta"]["tool_count"] == 1
    entry = built["tools"]["amap_gapi_poi_query_category_brand_cnt"]
    assert entry["mvp"] is True
    assert entry["capability_id"] == "poi_count_region"
    assert entry["required"] == ["type", "code"]
    assert entry["properties"]["type"]["enum"] == ["circle", "aoi"]


# ---------------------------------------------------------------------------
# 凭证安全：token / URL 不出现在任何交付物里
# ---------------------------------------------------------------------------


def _env_values() -> dict[str, str]:
    env_path = REPO_ROOT / ".env"
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _endpoint_host(endpoint: str) -> str:
    from urllib.parse import urlparse

    return urlparse(endpoint).hostname or ""


def test_no_token_or_endpoint_in_deliverables():
    values = _env_values()
    secrets = [v for k, v in values.items() if k in ("AMAP_MCP_TOKEN", "AMAP_API_KEY") and v]
    endpoints = [v for k, v in values.items() if k == "AMAP_MCP_URL" and v]
    hosts = [_endpoint_host(endpoint) for endpoint in endpoints]
    hosts = [host for host in hosts if host]
    targets = [
        LOCATION_DIR / "tool_registry.json",
        LOCATION_DIR / "provider.py",
        LOCATION_DIR / "mcp_client.py",
        LOCATION_DIR / "mcp_probe.py",
        LOCATION_DIR / "registry.py",
        LOCATION_DIR / "fixtures" / "mall.json",
        LOCATION_DIR / "fixtures" / "community.json",
        REPO_ROOT / "config" / "location_codes.yaml",
        REPO_ROOT / "amap_service.py",
        REPO_ROOT / "scripts" / "record_fixtures.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for secret in secrets:
            assert secret not in text, f"凭证出现在 {path.name}"
        for endpoint in endpoints:
            assert endpoint not in text, f"端点 URL 出现在 {path.name}"
        for host in hosts:
            assert host not in text, f"端点主机名出现在 {path.name}"
    # 注册表里也不允许出现任何 http(s) 链接
    registry_text = (LOCATION_DIR / "tool_registry.json").read_text(encoding="utf-8")
    assert "http://" not in registry_text and "https://" not in registry_text


# ---------------------------------------------------------------------------
# 探测脚本门禁：默认拒绝联网
# ---------------------------------------------------------------------------


def test_probe_requires_explicit_env_switch(monkeypatch, capsys):
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    with pytest.raises(SystemExit) as exc_info:
        mcp_probe.probe()
    assert "RIA_REAL_MCP" in str(exc_info.value)
    with pytest.raises(SystemExit):
        mcp_probe.main([])
    assert mcp_probe._gate_enabled() is False

    monkeypatch.setenv("RIA_REAL_MCP", "1")
    assert mcp_probe._gate_enabled() is True
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    assert mcp_probe._gate_enabled() is False


def test_probe_show_registry_is_offline(capsys):
    assert mcp_probe.main(["--show-registry"]) == 0
    out = capsys.readouterr().out
    assert "tool_registry.json" in out and "24" in out
    assert mcp_probe.MAX_REQUESTS == 5


def test_record_fixtures_script_is_gated_offline(capsys):
    script = REPO_ROOT / "scripts" / "record_fixtures.py"
    assert script.exists()
    spec = importlib.util.spec_from_file_location("record_fixtures_under_test", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    assert module.main(["--list"]) == 0
    assert "mock-mall-chunxi" in capsys.readouterr().out
    assert module.main(["--site", "mock-mall-chunxi", "--month", "202609", "--dry-run"]) == 0
    assert "dry-run" in capsys.readouterr().out
    # 未设置 RIA_REAL_MCP=1 时拒绝联网
    with pytest.raises(SystemExit) as exc_info:
        module.main(["--site", "mock-mall-chunxi", "--month", "202609"])
    assert "RIA_REAL_MCP" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 夹具：至少 2 组对照、结构完整、明确标注示例数据
# ---------------------------------------------------------------------------


def test_fixtures_two_contrast_sets_are_labeled_sample_data():
    names = fixture_loader.list_fixtures()
    assert set(names) >= {"mall", "community"}
    loaded = fixture_loader.load_all_fixtures()
    assert len(loaded) == 2

    for fx in loaded:
        assert fx["is_mock"] is True
        assert fx["fixture_month"] == "202609"
        assert fx["provenance"]["summary"]
        assert "示例数据" in fx["provenance"]["summary"]
        assert "非实时" in fx["provenance"]["summary"]
        joined = " ".join(fx["warnings"])
        assert "示例数据" in joined and "不是人数" in joined and "非实时" in joined
        mandatory_keys = [k for k in DEMOGRAPHIC_KEYS if k not in ("resident_ratio", "work_ratio")]
        for key in mandatory_keys:
            assert key in fx["demographics"], f"{fx['fixture_id']} demographics 缺少 {key}"
            assert key in fx["visitor_profile"], f"{fx['fixture_id']} visitor_profile 缺少 {key}"
        assert set(fx["daily_traffic"]) == {"workday", "weekend", "holiday"}
        assert fx["hourly_traffic"]
        assert fx["competition"]["count"] > 0
        assert fx["competition"]["density_per_km2"] > 0
        assert fx["reach"]["walk"] and fx["reach"]["summary"]
        # 分布值必须是 0–1 的小数
        for dist_key in ("age_distribution", "gender_distribution", "consumption_level"):
            for value in fx["demographics"][dist_key].values():
                assert 0.0 <= value <= 1.0
        assert sum(fx["demographics"]["age_distribution"].values()) == pytest.approx(1.0, abs=0.01)


def test_fixtures_have_different_values():
    mall = fixture_loader.load_fixture("mall")
    community = fixture_loader.load_fixture("community")

    assert mall["site"]["id"] != community["site"]["id"]
    assert mall["site"]["type"] == "mall" and community["site"]["type"] == "community"
    assert mall["demographics"]["uv_index"] != community["demographics"]["uv_index"]
    assert mall["daily_traffic"]["weekend"] != community["daily_traffic"]["weekend"]
    assert mall["hourly_traffic"]["18"] != community["hourly_traffic"]["18"]
    assert mall["competition"]["count"] != community["competition"]["count"]
    assert mall["reach"]["walk"]["10"] != community["reach"]["walk"]["10"]
    assert mall["visitor_profile"]["uv_index"] != community["visitor_profile"]["uv_index"]
    # 商场店：指数更高、竞争更密集、步行覆盖更大
    assert mall["demographics"]["uv_index"] > community["demographics"]["uv_index"]
    assert mall["competition"]["density_per_km2"] > community["competition"]["density_per_km2"]
    assert mall["reach"]["walk"]["10"] > community["reach"]["walk"]["10"]


def test_fixtures_json_is_serializable_and_finite():
    for fx in fixture_loader.load_all_fixtures():
        blob = json.dumps(fx, ensure_ascii=False)
        data = json.loads(blob)
        for value in data["daily_traffic"].values():
            assert math.isfinite(value)
        for value in data["hourly_traffic"].values():
            assert math.isfinite(value)
