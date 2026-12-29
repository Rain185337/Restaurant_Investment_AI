"""T3 场景模板单测：list_templates / get_template / build_plan_draft 与来源完整性。"""
from __future__ import annotations

import copy
import json

import pytest
import yaml

from ria.contracts import (
    SLOT_FIELDS,
    STORE_TYPES,
    Assumption,
    CostParams,
    PlanDraft,
    RiaValidationError,
    SiteSpec,
    Slot,
    SourceRef,
    UserProfile,
)
from ria.scenarios import build_plan_draft, get_template, list_templates
from ria.scenarios import templates as _templates_module
from ria.scenarios.templates import RANGE_FIELDS, SECTION_FIELDS
from tests.fixtures.samples import sample_user_profile


def _has_range(node) -> bool:
    return isinstance(node, dict) and {"low", "base", "high"} <= set(node.keys())


def _iter_range_nodes(node, path=""):
    if isinstance(node, dict):
        if _has_range(node):
            yield path, node
            return
        for key, value in node.items():
            yield from _iter_range_nodes(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_range_nodes(value, f"{path}[{index}]")


def test_list_templates_returns_mall_and_community_summaries():
    templates = list_templates()
    assert isinstance(templates, list)
    by_type = {t["store_type"]: t for t in templates}
    assert {"mall", "community"} <= set(by_type)
    for store_type, summary in by_type.items():
        assert store_type in STORE_TYPES
        assert summary["label"]
        assert summary["description"]
        assert summary["editable"] is True
        assert summary["area_sqm"]["low"] <= summary["area_sqm"]["base"] <= summary["area_sqm"]["high"]
        assert summary["location_scope"]["type"] in ("aoi", "circle")
        assert summary["business_hours"]["open"] and summary["business_hours"]["close"]
        assert summary["sources"]
    json.dumps(templates, ensure_ascii=False)


def test_mall_template_fields_and_scope():
    tpl = get_template("mall")
    assert tpl["store_type"] == "mall"
    assert tpl["label"] == "商场店"
    assert tpl["editable"] is True
    for field in RANGE_FIELDS:
        assert field in tpl, f"缺少字段 {field}"
    for section in SECTION_FIELDS:
        assert section in tpl, f"缺少段落 {section}"
    # 面积 40–80㎡、商圈 AOI、租金/人工参考区间、典型竞争强度、周末/傍晚高峰、营业时段
    assert tpl["area_sqm"]["low"] == 40
    assert tpl["area_sqm"]["high"] == 80
    assert tpl["location_scope"]["type"] == "aoi"
    assert tpl["location_scope"]["radius_m"] is None
    assert tpl["monthly_rent"]["low"] < tpl["monthly_rent"]["base"] < tpl["monthly_rent"]["high"]
    assert tpl["average_salary"]["low"] <= tpl["average_salary"]["base"] <= tpl["average_salary"]["high"]
    assert tpl["competition"]["typical_density_per_km2"]["base"] > 0
    assert tpl["traffic_pattern"]["weekend_peak"] is True
    assert tpl["business_hours"]["open"] == "10:00"
    assert tpl["business_hours"]["close"] == "22:00"
    assert len(tpl["business_hours"]["peak_periods"]) >= 1
    assert "周末" in tpl["traffic_pattern"]["label"] or "周末" in tpl["traffic_pattern"]["note"]
    assert "19" in " ".join(tpl["business_hours"]["peak_periods"]) or "17:00-20:00" in tpl["business_hours"]["peak_periods"]


def test_community_template_fields_and_scope():
    tpl = get_template("community")
    assert tpl["store_type"] == "community"
    assert tpl["label"] == "社区店"
    assert tpl["area_sqm"]["low"] == 30
    assert tpl["area_sqm"]["high"] == 60
    scope = tpl["location_scope"]
    assert scope["type"] == "circle"
    assert _has_range(scope["radius_m"])
    assert scope["radius_m"]["low"] == 500
    assert scope["radius_m"]["base"] == 800
    assert scope["radius_m"]["high"] == 1000
    assert "居住" in tpl["customer_profile"]["label"] or "居住" in tpl["customer_profile"]["note"]
    assert _has_range(tpl["delivery"]["delivery_share"])
    assert tpl["delivery"]["delivery_share"]["base"] >= 0.30
    assert "步行" in tpl["delivery"]["note"] or "步行" in tpl["delivery"]["label"]


def test_every_range_and_section_has_source_ref():
    for store_type in ("mall", "community"):
        tpl = get_template(store_type)
        range_nodes = list(_iter_range_nodes(tpl))
        assert range_nodes
        for path, node in range_nodes:
            source = node.get("source")
            assert isinstance(source, dict), f"{store_type}:{path} 缺少来源"
            assert source.get("label"), f"{store_type}:{path} 来源缺少 label"
            assert source.get("kind") in ("user", "public", "mcp", "benchmark", "assumption")
        for section in SECTION_FIELDS:
            source = tpl[section].get("source")
            assert isinstance(source, dict) and source.get("label"), f"{store_type}.{section} 缺少来源"
            assert tpl[section].get("note") or tpl[section].get("label")


def test_template_assumptions_all_carry_sources_and_cover_fields():
    for store_type in ("mall", "community"):
        tpl = get_template(store_type)
        assumptions = tpl["assumptions"]
        assert isinstance(assumptions, list) and assumptions
        fields = {a["field"] for a in assumptions}
        assert set(RANGE_FIELDS) <= fields
        for section in SECTION_FIELDS:
            assert section in fields
        for a in assumptions:
            assert a["text"]
            source = a["source"]
            assert isinstance(source, dict)
            assert source.get("kind") in ("user", "public", "mcp", "benchmark", "assumption")
            assert source.get("label")
        # 来源汇总包含全部假设来源
        source_labels = {s["label"] for s in tpl["sources"]}
        for a in assumptions:
            assert a["source"]["label"] in source_labels


def test_no_money_like_range_is_without_source():
    """递归检查：模板中任何 low/base/high 区间都必须带来源（不得有来源不明的硬编码金额）。"""
    for store_type in ("mall", "community"):
        tpl = get_template(store_type)
        for path, node in _iter_range_nodes(tpl):
            source = node.get("source")
            assert isinstance(source, dict) and source.get("label"), (
                f"{store_type}:{path} 区间缺少来源：{node}"
            )
        # 顶部 sources 中每条来源都可序列化且字段完整
        json.dumps(tpl, ensure_ascii=False)
        assert tpl["area_sqm"]["source"]["kind"] == "assumption"


def test_get_template_returns_independent_copy():
    first = get_template("mall")
    original_base = first["area_sqm"]["base"]
    first["area_sqm"]["base"] = 999
    first["assumptions"].clear()
    second = get_template("mall")
    assert second["area_sqm"]["base"] == original_base
    assert second["assumptions"]
    # 修改列表内容不污染内部配置
    tpl_json = json.loads(json.dumps(second, ensure_ascii=False))
    assert tpl_json["store_type"] == "mall"


def test_invalid_store_type_raises_chinese_validation_error():
    for bad in ("street", "unknown", "", None, 123):
        with pytest.raises(RiaValidationError) as exc:
            get_template(bad)  # type: ignore[arg-type]
        assert "店型" in str(exc.value) or "模板" in str(exc.value)


def test_build_plan_draft_mall_without_profile():
    draft = build_plan_draft("mall")
    tpl = get_template("mall")
    assert isinstance(draft, PlanDraft)
    assert draft.plan_id is None and draft.version_id is None
    assert draft.snapshot is None and draft.revenue is None and draft.calc is None
    assert draft.profile.store_type == "mall"
    assert draft.profile.area_sqm == tpl["area_sqm"]["base"]
    assert draft.profile.monthly_rent == tpl["monthly_rent"]["base"]
    assert draft.profile.average_salary == tpl["average_salary"]["base"]
    assert draft.profile.franchise_fee == tpl["franchise_fee"]["base"]
    assert isinstance(draft.params, CostParams)
    assert draft.params.store_type == "mall"
    assert draft.params.store_area == tpl["area_sqm"]["base"]
    assert draft.params.monthly_rent == tpl["monthly_rent"]["base"]
    assert draft.params.average_salary == tpl["average_salary"]["base"]
    assert draft.params.franchise_fee == tpl["franchise_fee"]["base"]
    assert draft.params.decoration_cost_per_sqm == tpl["decoration_cost_per_sqm"]["base"]
    assert draft.params.equipment_cost == tpl["equipment_cost"]["base"]
    assert draft.params.operating_days_per_month == tpl["operating_days_per_month"]["base"]
    assert draft.params.budget is None
    # slots 覆盖规范槽位，模板默认值标记为 AI 推断待确认
    assert set(draft.slots) == set(SLOT_FIELDS)
    assert all(isinstance(slot, Slot) for slot in draft.slots.values())
    assert draft.slots["store_type"].status == "ai_inferred_unconfirmed"
    assert draft.slots["area_sqm"].status == "ai_inferred_unconfirmed"
    assert isinstance(draft.slots["area_sqm"].source, SourceRef)
    assert draft.slots["city"].status == "missing"
    assert draft.slots["city"].value is None
    # 占位点位（未调用位置服务）
    assert draft.sites and isinstance(draft.sites[0], SiteSpec)
    assert draft.selected_site is draft.sites[0]
    assert draft.sites[0].id == "template-mall-site"
    assert draft.sites[0].is_mock is True
    assert draft.sites[0].extra.get("placeholder") is True
    # assumptions 来自模板且全部带来源
    assert draft.assumptions
    assert all(isinstance(a, Assumption) for a in draft.assumptions)
    assert all(isinstance(a.source, SourceRef) for a in draft.assumptions)
    assert draft.extra["template_store_type"] == "mall"
    assert draft.extra["template_placeholder_site"] is True
    assert draft.extra["not_persisted"] is True
    assert draft.extra["no_location_or_calc_called"] is True
    assert "未落库" in draft.notes or "草稿" in draft.notes
    assert draft.created_at and draft.updated_at
    # 可序列化往返
    payload = draft.to_dict()
    json.dumps(payload, ensure_ascii=False)
    again = PlanDraft.from_dict(payload)
    assert again.profile.store_type == "mall"
    assert again.params.store_type == "mall"
    assert again.extra["template_store_type"] == "mall"


def test_build_plan_draft_community_without_profile():
    draft = build_plan_draft("community")
    tpl = get_template("community")
    assert draft.profile.store_type == "community"
    assert draft.profile.area_sqm == tpl["area_sqm"]["base"]
    assert draft.params.store_type == "community"
    assert draft.params.store_area == tpl["area_sqm"]["base"]
    assert draft.params.monthly_rent == tpl["monthly_rent"]["base"]
    assert draft.sites[0].type == "community"
    assert draft.sites[0].radius_m == 800.0
    assert draft.slots["store_type"].value == "community"
    assert draft.assumptions
    assert all(a.source is not None for a in draft.assumptions)
    assert "社区店" in draft.name


def test_build_plan_draft_preserves_profile_and_does_not_mutate_input():
    profile = sample_user_profile()
    original = copy.deepcopy(profile.to_dict())
    draft = build_plan_draft("mall", profile)
    # 输入 profile 不被修改
    assert profile.to_dict() == original
    # 用户已有值保留，且槽位标记为 user_provided
    assert draft.profile.area_sqm == 40.0
    assert draft.profile.monthly_rent == 10000.0
    assert draft.profile.average_salary == 5000.0
    assert draft.profile.franchise_fee == 80000.0
    assert draft.profile.store_type == "mall"
    assert draft.profile.reference_store is not None
    assert draft.profile.reference_store.daily_customers == 150.0
    assert draft.params.monthly_rent == 10000.0
    assert draft.params.store_area == 40.0
    assert draft.params.average_salary == 5000.0
    assert draft.slots["monthly_rent"].status == "user_provided"
    assert draft.slots["monthly_rent"].value == 10000.0
    assert isinstance(draft.slots["monthly_rent"].source, SourceRef)
    assert draft.slots["store_type"].status == "user_provided"
    assert "示例奶茶品牌" in draft.name and "商场店" in draft.name
    # 未提供的字段仍由模板/缺失状态填充
    assert draft.slots["city"].value == "成都"
    assert draft.slots["city"].status == "user_provided"
    assert draft.slots["experience"].status == "user_provided"


def test_build_plan_draft_community_with_profile_keeps_user_values():
    profile = UserProfile(category="奶茶", budget=250000.0, monthly_rent=5000.0)
    draft = build_plan_draft("community", profile)
    assert draft.profile.store_type == "community"
    assert draft.profile.monthly_rent == 5000.0
    assert draft.profile.average_salary == 4500.0  # 模板默认填充
    assert draft.profile.area_sqm == 45.0  # 模板默认填充
    assert draft.params.monthly_rent == 5000.0
    assert draft.params.budget == 250000.0
    assert draft.slots["monthly_rent"].status == "user_provided"
    assert draft.slots["average_salary"].status == "ai_inferred_unconfirmed"
    assert draft.slots["budget"].status == "user_provided"
    assert draft.extra["defaults_applied"] == ["store_type", "area_sqm", "average_salary", "franchise_fee"] or set(
        draft.extra["defaults_applied"]
    ) >= {"store_type", "area_sqm", "average_salary", "franchise_fee"}


def test_build_plan_draft_accepts_mapping_profile_and_rejects_invalid():
    draft = build_plan_draft("mall", {"category": "奶茶", "budget": 300000})
    assert draft.profile.category == "奶茶"
    assert draft.profile.budget == 300000
    assert draft.profile.store_type == "mall"
    with pytest.raises(RiaValidationError):
        build_plan_draft("mall", 123)  # type: ignore[arg-type]
    with pytest.raises(RiaValidationError):
        build_plan_draft("street")
    with pytest.raises(RiaValidationError):
        build_plan_draft("community", ["bad"])


def test_template_sources_have_no_fake_credentials_or_network_urls():
    for store_type in ("mall", "community"):
        tpl = get_template(store_type)
        for source in tpl["sources"]:
            assert source.get("kind") in ("assumption", "benchmark", "user")
            assert not source.get("url")
            assert "token" not in json.dumps(source, ensure_ascii=False).lower()


# ---------------------------------------------------------------------------
# 配置校验（用 tmp_path 写临时 YAML/JSON 配置，不动真实 config/scenarios.yaml）
# ---------------------------------------------------------------------------

_ORIGINAL_CONFIG_PATH = _templates_module._CONFIG_PATH
_TEMP_CONFIG_COUNTER = {"n": 0}


def _raw_config():
    return yaml.safe_load(_ORIGINAL_CONFIG_PATH.read_text(encoding="utf-8"))


def _write_temp_config(tmp_path, raw):
    _TEMP_CONFIG_COUNTER["n"] += 1
    path = tmp_path / f"scenarios_{_TEMP_CONFIG_COUNTER['n']}.yaml"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return path


def _expect_config_error(tmp_path, monkeypatch, raw, keyword):
    _templates_module._load_internal_cached.cache_clear()
    path = _write_temp_config(tmp_path, raw)
    monkeypatch.setattr(_templates_module, "_CONFIG_PATH", path)
    with pytest.raises(RiaValidationError) as exc:
        list_templates()
    assert keyword in str(exc.value)


def test_config_rejects_undefined_source(tmp_path, monkeypatch):
    raw = _raw_config()
    raw["templates"]["mall"]["area_sqm"]["source"] = "no_such_source"
    _expect_config_error(tmp_path, monkeypatch, raw, "未定义的来源")


def test_config_rejects_range_without_source(tmp_path, monkeypatch):
    raw = _raw_config()
    del raw["templates"]["mall"]["monthly_rent"]["source"]
    _expect_config_error(tmp_path, monkeypatch, raw, "缺少来源")


def test_config_rejects_invalid_range_order_and_negative(tmp_path, monkeypatch):
    raw = _raw_config()
    raw["templates"]["mall"]["area_sqm"]["low"] = 100
    raw["templates"]["mall"]["area_sqm"]["base"] = 60
    _expect_config_error(tmp_path, monkeypatch, raw, "low ≤ base ≤ high")

    raw = _raw_config()
    raw["templates"]["community"]["monthly_rent"]["low"] = -5
    _expect_config_error(tmp_path, monkeypatch, raw, "不能为负")

    raw = _raw_config()
    raw["templates"]["community"]["monthly_rent"]["base"] = "not-a-number"
    _expect_config_error(tmp_path, monkeypatch, raw, "必须是数值")


def test_config_rejects_missing_field_or_section(tmp_path, monkeypatch):
    raw = _raw_config()
    del raw["templates"]["mall"]["monthly_rent"]
    _expect_config_error(tmp_path, monkeypatch, raw, "缺少字段")

    raw = _raw_config()
    del raw["templates"]["community"]["business_hours"]
    _expect_config_error(tmp_path, monkeypatch, raw, "缺少段落")


def test_config_rejects_nested_range_without_source_or_invalid(tmp_path, monkeypatch):
    raw = _raw_config()
    raw["templates"]["mall"]["competition"]["typical_density_per_km2"]["low"] = 99
    _expect_config_error(tmp_path, monkeypatch, raw, "low ≤ base ≤ high")

    raw = _raw_config()
    del raw["templates"]["mall"]["delivery"]["delivery_share"]["source"]
    _expect_config_error(tmp_path, monkeypatch, raw, "缺少来源")


def test_config_rejects_missing_placeholder_source_and_missing_template(tmp_path, monkeypatch):
    raw = _raw_config()
    del raw["source_refs"]["template_site_placeholder"]
    _expect_config_error(tmp_path, monkeypatch, raw, "占位点位来源")

    raw = _raw_config()
    del raw["templates"]["community"]
    _expect_config_error(tmp_path, monkeypatch, raw, "至少需要 community 模板")


def test_config_rejects_bad_top_level_and_circle_without_radius(tmp_path, monkeypatch):
    _templates_module._load_internal_cached.cache_clear()
    path = tmp_path / "bad.yaml"
    path.write_text("- not-a-mapping\n", encoding="utf-8")
    monkeypatch.setattr(_templates_module, "_CONFIG_PATH", path)
    with pytest.raises(RiaValidationError) as exc:
        list_templates()
    assert "顶层必须是映射" in str(exc.value)

    raw = _raw_config()
    raw["templates"]["community"]["location_scope"]["radius_m"] = None
    _expect_config_error(tmp_path, monkeypatch, raw, "radius_m")

    raw = _raw_config()
    raw["templates"]["mall"]["location_scope"]["type"] = "polygon"
    _expect_config_error(tmp_path, monkeypatch, raw, "location_scope.type")


def test_config_supports_inline_source_mapping_and_rejects_bad_source(tmp_path, monkeypatch):
    raw = _raw_config()
    raw["templates"]["mall"]["area_sqm"]["source"] = {
        "kind": "assumption",
        "label": "内联来源假设",
    }
    _templates_module._load_internal_cached.cache_clear()
    path = _write_temp_config(tmp_path, raw)
    monkeypatch.setattr(_templates_module, "_CONFIG_PATH", path)
    tpl = get_template("mall")
    assert tpl["area_sqm"]["source"]["label"] == "内联来源假设"

    raw = _raw_config()
    raw["templates"]["mall"]["area_sqm"]["source"] = 12345
    _expect_config_error(tmp_path, monkeypatch, raw, "source 字段格式非法")
