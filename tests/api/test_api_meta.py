"""/api/v1/health 与 /api/v1/meta 契约测试（离线 mock，全量元数据字段核对）。"""
from __future__ import annotations

from ria.contracts import (
    COST_PARAM_GROUPS,
    COST_PARAM_LABELS,
    STORE_TYPE_LABELS,
    STORE_TYPES,
)
from ria.ui import display, flows


def test_health_returns_ok_and_offline_modes(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.2.0"
    assert body["provider_mode"] == "mock"
    assert body["llm_mode"] == "rule"


def test_health_reflects_llm_provider_env(client, monkeypatch):
    monkeypatch.setenv("RIA_LLM_PROVIDER", "openai")
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["llm_mode"] == "llm"


def test_meta_exposes_fixed_compliance_copy(client):
    resp = client.get("/api/v1/meta")
    assert resp.status_code == 200
    meta = resp.json()
    badges = meta["badges"]
    assert badges["mock"] == display.MOCK_BADGE
    assert badges["live"] == display.LIVE_BADGE
    assert "示例数据（mock" in badges["mock"]
    assert "实时 MCP" in badges["live"]
    assert badges["mock_mode"] == flows.MOCK_MODE_LABEL
    assert badges["mcp_mode"] == flows.MCP_MODE_LABEL
    assert "指数不是人数" in badges["index_note"]
    assert "月均非实时" in badges["index_note"]
    assert "不构成投资建议" in badges["disclaimer"]
    assert meta["demo_sentence"] == flows.DEMO_SENTENCE


def test_meta_exposes_defaults_and_llm_mode_text(client, monkeypatch):
    meta = client.get("/api/v1/meta").json()
    assert meta["default_provider_mode"] == "mock"
    assert meta["default_month"] == "202609"
    assert meta["llm_mode_text"] == "规则抽取模式"
    monkeypatch.setenv("RIA_LLM_PROVIDER", "openai")
    assert client.get("/api/v1/meta").json()["llm_mode_text"] == "LLM 增强模式"


def test_meta_cost_param_groups_and_field_meta_cover_all_fields(client):
    meta = client.get("/api/v1/meta").json()
    assert meta["cost_param_groups"] == COST_PARAM_GROUPS
    field_meta = meta["param_field_meta"]
    assert set(field_meta) == set(COST_PARAM_LABELS)
    group_of = {key: group for group, keys in COST_PARAM_GROUPS.items() for key in keys}
    for key, item in field_meta.items():
        assert item["label"], f"{key} 缺少中文标签"
        assert item["group"] == group_of[key], f"{key} 分组错误"
        assert item["type"] in ("number", "int", "text", "list", "select", "boolean", "object")
    # 代表性字段的类型 / 单位 / 区间
    assert field_meta["brand_name"]["type"] == "text"
    assert field_meta["brand_name"]["label"] == "品牌名称"
    assert field_meta["store_type"]["type"] == "select"
    assert [opt["value"] for opt in field_meta["store_type"]["options"]] == list(STORE_TYPES)
    assert field_meta["monthly_rent"]["label"] == "月租金"
    assert field_meta["monthly_rent"]["unit"] == "元/月"
    assert field_meta["monthly_rent"]["step"] == 100.0
    assert field_meta["material_cost_ratio"]["min"] == 0.0
    assert field_meta["material_cost_ratio"]["max"] == 1.0
    assert field_meta["employees"]["type"] == "int"
    assert field_meta["ramp_curve"]["type"] == "list"
    assert field_meta["extras"]["type"] == "object"
    assert field_meta["budget"]["help"]
    assert field_meta["depreciable_asset_keys"]["type"] == "select"
    assert len(field_meta["depreciable_asset_keys"]["options"]) >= 3


def test_meta_store_type_and_depreciable_options(client):
    meta = client.get("/api/v1/meta").json()
    assert meta["store_type_options"] == [
        {"value": code, "label": STORE_TYPE_LABELS[code]} for code in STORE_TYPES
    ]
    labels = meta["depreciable_key_labels"]
    assert labels["decoration_cost"] == "装修工程"
    assert labels["equipment_cost"] == "设备购置"
    assert labels["software_system_cost"] == "软件系统"


def test_meta_templates_have_summary_rows(client):
    meta = client.get("/api/v1/meta").json()
    templates = meta["templates"]
    assert templates, "模板清单不能为空"
    expected_keys = {str(item.get("store_type")) for item in flows.list_templates()}
    assert {item["key"] for item in templates} == expected_keys
    for item in templates:
        assert item["label"]
        assert item["store_type"] == item["key"]
        assert item["description"]
        assert item["summary_rows"], f"模板 {item['key']} 缺少要点行"
        for row in item["summary_rows"]:
            assert isinstance(row, list) and len(row) == 2
            assert row[0] and row[1]


def test_meta_field_audit_rules_and_contract_config(client):
    meta = client.get("/api/v1/meta").json()
    rules = meta["field_audit_rules"]
    assert "fire_safety" in rules["property_checks"]
    assert "visibility_cone" in rules["micro_exposure"]["weights"]
    defaults = meta["contract_defaults"]
    assert defaults["discount_rate_annual"] > 0
    assert defaults["lease"]
    assert meta["contract_rules"] == flows.contract_rules_config()
    sample = meta["channel_defaults_sample"]
    assert sample["category_key"]
    assert 0.0 <= sample["default_delivery_share"] <= 1.0


def test_meta_exposes_enum_labels_and_field_audit_form(client):
    meta = client.get("/api/v1/meta").json()
    assert meta["slot_order"][0] == "budget"
    assert meta["slot_labels"]["city"] == "城市"
    assert meta["view_names"][0] == "对话开户"
    labels = meta["enum_labels"]
    assert labels["risk_preference"]["conservative"] == "保守"
    assert labels["store_type"]["mall"] == "商场店"
    assert labels["day_type"]["workday"] == "工作日"
    assert labels["slot_status"]["ai_inferred_unconfirmed"] == "AI 推断待确认"
    form = meta["field_audit_form"]
    assert [opt["value"] for opt in form["property_status_options"]] == [
        "unknown",
        "pass",
        "fail_blocking",
        "fail_remediable",
    ]
    assert [opt["value"] for opt in form["mode_options"]] == [
        "auto",
        "footfall_funnel",
        "competitor_ticket",
    ]
    assert [opt["value"] for opt in form["relative_factor_options"]] == ["low", "base", "high"]
