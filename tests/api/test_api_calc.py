"""API 单测：/api/v1/calc（模板 / 双渠道默认 / evaluate P0/P1/P2 / screen）。

全部离线 mock + tmp_path 隔离（见 tests/api/conftest.py），不访问外网、不污染 data/。
"""
from __future__ import annotations

import pytest

from ria.calc import compute
from ria.contracts import CostParams, UserProfile
from ria.location import MockLocationProvider
from ria.ui import flows

MONTH = "202609"


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _plan() -> dict:
    return flows.quick_default_plan()


def _profile_dict(**overrides) -> dict:
    data = _plan()["profile"].to_dict()
    data.update(overrides)
    return data


def _params_dict(**overrides) -> dict:
    params = _plan()["params"]
    params.daily_customers = 150.0
    params.average_order_value = 22.0
    data = params.to_dict()
    data.update(overrides)
    return data


def _mock_snapshot():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {site.type: site for site in sites}
    return provider.fetch_snapshot(by_type["mall"], MONTH)


def _evaluate(client, **overrides):
    payload = {
        "profile": _profile_dict(),
        "params": _params_dict(),
        "include_monte_carlo": False,
        "include_cashflow": False,
        "include_lifecycle": False,
    }
    payload.update(overrides)
    return client.post("/api/v1/calc/evaluate", json=payload)


# ---------------------------------------------------------------------------
# 模板 / 渠道默认
# ---------------------------------------------------------------------------


def test_calc_templates_returns_full_metadata(client):
    resp = client.get("/api/v1/calc/templates")
    assert resp.status_code == 200
    templates = resp.json()["templates"]
    keys = {t["key"] for t in templates}
    assert {"mall", "community"} <= keys
    for item in templates:
        assert item["label"] and item["description"]
        assert isinstance(item["summary_rows"], list) and item["summary_rows"]
        assert all(len(row) == 2 for row in item["summary_rows"])


def test_calc_apply_template_by_key_and_label_keeps_manual_inputs(client):
    resp = client.post(
        "/api/v1/calc/apply-template",
        json={
            "template_key": "mall",
            "profile": _profile_dict(),
            "base_params": _params_dict(),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["template_label"] == "商场店"
    assert isinstance(data["detail"], dict) and data["detail"]["store_type"] == "mall"
    assert data["params"]["extras"]["defaults_used"] is True
    # 模板不提供日客流/客单价：沿用当前已有输入
    assert data["params"]["daily_customers"] == pytest.approx(150.0)
    assert data["params"]["average_order_value"] == pytest.approx(22.0)
    assert data["summary_rows"]

    # 中文标签同样可解析；不传 base_params 时模板日客流/客单价为 0
    resp_label = client.post(
        "/api/v1/calc/apply-template",
        json={"template_key": "社区店", "profile": _profile_dict()},
    )
    assert resp_label.status_code == 200
    label_data = resp_label.json()
    assert label_data["template_label"] == "社区店"
    assert label_data["params"]["daily_customers"] == pytest.approx(0.0)
    assert label_data["params"]["average_order_value"] == pytest.approx(0.0)


def test_calc_apply_template_unknown_key_returns_422_chinese(client):
    resp = client.post(
        "/api/v1/calc/apply-template",
        json={"template_key": "不存在的模板", "profile": _profile_dict()},
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "未知的场景模板" in error["message"]


def test_calc_channel_defaults_returns_category_and_store_overrides(client):
    resp = client.post(
        "/api/v1/calc/channel-defaults",
        json={"profile": _profile_dict(category="奶茶")},
    )
    assert resp.status_code == 200
    defaults = resp.json()["defaults"]
    assert defaults["category_key"] == "milk_tea"
    assert 0.0 < float(defaults["default_delivery_share"]) <= 1.0
    assert float(defaults["max_orders_per_sqm_day"]) > 0.0
    assert defaults["delivery_share_source"]

    resp2 = client.post(
        "/api/v1/calc/channel-defaults",
        json={"profile": _profile_dict(category="奶茶"), "store_type": "community"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["defaults"]["category_key"] == "milk_tea"


# ---------------------------------------------------------------------------
# evaluate：P0 基线 + R4 双口径 + 校验
# ---------------------------------------------------------------------------


def test_calc_evaluate_p0_baseline_and_r4_dual_rule_caliber(client):
    payload = {
        "profile": _profile_dict(budget=100000.0),
        "params": _params_dict(budget=100000.0),
        "defaults_confirmed": False,
    }
    resp = _evaluate(client, **payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["validation_error"] is None
    assert data["revenue"] is None
    assert data["monte_carlo"] is None
    assert data["cashflow_timeline"] is None
    assert data["lifecycle"] is None
    assert isinstance(data["hints"], list)
    assert data["warnings"] == []
    assert data["effective_params"]["extras"]["defaults_used"] is True

    calc = data["calc"]
    assert calc["total_initial_investment"] > 0
    assert calc["monthly_revenue"] > 0

    # R4：计算用不带 calc 的规则；展示/记录用带 calc 的规则（预算超支规则只在展示侧出现）
    display_rules = [r["rule"] for r in data["profile_rules"]["rules"]]
    assert "budget_over" in display_rules
    profile = UserProfile.from_dict(payload["profile"])
    params = CostParams.from_dict(payload["params"])
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    compute_outcome = flows.apply_rules(profile, params)
    expected_calc = compute(compute_outcome.params, profile, level="base")
    assert data["effective_params"]["monthly_rent"] == pytest.approx(
        compute_outcome.params.monthly_rent
    )
    assert calc["monthly_net_profit"] == pytest.approx(expected_calc.monthly_net_profit)
    assert calc["total_initial_investment"] == pytest.approx(
        expected_calc.total_initial_investment
    )
    assert data["decision_support"]["decision_gate"]["gate_status"]
    assert isinstance(data["decision_support"]["risks"], list)
    assert data["decision_support"]["reverse_stress"]["target_payback_months"] > 0


def test_calc_evaluate_with_snapshot_revenue_and_defaults_confirmed(client):
    snapshot = _mock_snapshot()
    resp = _evaluate(
        client,
        profile=_profile_dict(),
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
        defaults_confirmed=True,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["revenue"] is not None
    assert data["revenue"]["is_mock"] is True
    assert data["revenue"]["monthly_revenue"]["base"] > 0
    assert data["calc"]["monthly_revenue"] > 0
    # 用户确认核对后不再标注 defaults_used
    assert data["effective_params"]["extras"]["defaults_used"] is False


def test_calc_evaluate_invalid_params_returns_422_chinese(client):
    resp = client.post(
        "/api/v1/calc/evaluate",
        json={
            "profile": _profile_dict(),
            "params": _params_dict(daily_customers=0.0, average_order_value=0.0),
        },
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "参数校验失败" in error["message"]
    assert "客单价" in error["message"]

    # 缺必填字段 → 422 中文请求校验错误
    missing = client.post("/api/v1/calc/evaluate", json={"profile": _profile_dict()})
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# evaluate：P0-1 参考店 / 横向校准、P0-4 招商核验、P1-3 实地踩点
# ---------------------------------------------------------------------------


def test_calc_evaluate_reference_store_and_peer_calibration(client):
    snapshot = _mock_snapshot()
    ref = {
        "daily_customers": 180.0,
        "traffic_index": 320000.0,
        "average_order_value": 21.0,
        "store_name": "测试参考店",
    }
    resp = _evaluate(
        client,
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
        reference_store=ref,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["revenue"]["calibration"] == "reference_store"
    assert "参考店校准" in data["revenue"]["calibration_note"]
    assert "180.00" in data["revenue"]["calibration_note"]

    peer = _evaluate(
        client,
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
        use_peer=True,
    )
    assert peer.status_code == 200
    peer_data = peer.json()
    assert peer_data["revenue"]["calibration"] == "peer_relative"
    assert len(peer_data["peer_pairs"]) >= 2
    assert all(item["site"]["id"] for item in peer_data["peer_pairs"])
    assert all(item["revenue"]["monthly_revenue"]["base"] > 0 for item in peer_data["peer_pairs"])


def test_calc_evaluate_franchise_claim_and_field_audit_hard_block(client):
    snapshot = _mock_snapshot()
    # 招商宣称核验：仅作对照（不进入确定性测算）
    claim_resp = _evaluate(
        client,
        snapshot=snapshot.to_dict(),
        franchise_claim={"daily_customers": 800, "monthly_revenue": 900000, "payback_months": 3},
    )
    assert claim_resp.status_code == 200
    claim_data = claim_resp.json()
    info = claim_data["decision_support"]["franchise_claim"]
    assert info["provided"] is True
    assert info["over_optimistic"] is True
    assert claim_data["calc"]["monthly_net_profit"] == pytest.approx(
        _evaluate(client, snapshot=snapshot.to_dict()).json()["calc"]["monthly_net_profit"]
    )

    # 实地踩点硬伤（不可整改）→ PROPERTY_COMPLIANCE_BLOCK 红线拦截
    blocked = _evaluate(
        client,
        snapshot=snapshot.to_dict(),
        field_audit={"property_checks": {"fire_safety": "fail_blocking"}},
    )
    assert blocked.status_code == 200
    blocked_data = blocked.json()
    risk_codes = [r["code"] for r in blocked_data["decision_support"]["risks"]]
    assert "PROPERTY_COMPLIANCE_BLOCK" in risk_codes
    assert blocked_data["decision_support"]["decision_gate"]["counts"]["hard_kill"] >= 1
    assert blocked_data["decision_support"]["decision_gate"]["gate_status"] == "red_blocked"

    # 实地踩点合规 + 过路漏斗实测 → field_audit 校准
    audit_ok = {
        "property_checks": {
            "fire_safety": "pass",
            "power_capacity": "pass",
            "water_drainage": "pass",
        },
        "micro_exposure": {
            "visibility_cone": 4.0,
            "main_flow_side": 4.0,
            "storefront_width_access": 4.0,
            "sun_shade_side": 4.0,
        },
        "mode": "footfall_funnel",
        "daily_effective_footfall": 4200.0,
    }
    ok_resp = _evaluate(
        client,
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
        field_audit=audit_ok,
    )
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["revenue"]["calibration"] == "field_audit"
    assert "PROPERTY_COMPLIANCE_BLOCK" not in [
        r["code"] for r in ok_data["decision_support"]["risks"]
    ]
    assert ok_data["effective_params"]["extras"]["field_audit"]["mode"] == "footfall_funnel"


# ---------------------------------------------------------------------------
# evaluate：P1/P2 开关不改基线
# ---------------------------------------------------------------------------


def test_calc_evaluate_p1_p2_diagnostics_do_not_change_p0_baseline(client):
    snapshot = _mock_snapshot()
    baseline = _evaluate(client, snapshot=snapshot.to_dict())
    assert baseline.status_code == 200
    baseline_data = baseline.json()

    full = _evaluate(
        client,
        snapshot=snapshot.to_dict(),
        include_monte_carlo=True,
        include_cashflow=True,
        include_lifecycle=True,
    )
    assert full.status_code == 200
    data = full.json()
    # 未开启渠道/淡旺季/合同开关：确定性测算与 P0 基线逐位一致
    assert data["calc"]["monthly_net_profit"] == pytest.approx(
        baseline_data["calc"]["monthly_net_profit"]
    )
    assert data["calc"]["total_initial_investment"] == pytest.approx(
        baseline_data["calc"]["total_initial_investment"]
    )
    assert data["monte_carlo"]["n_trials"] > 0
    assert data["monte_carlo"]["profit_p50"] is not None
    assert data["lifecycle"]["enabled"] is False
    assert data["cashflow_timeline"] is None
    assert data["warnings"] == []


def test_calc_evaluate_p1_channel_seasonality_and_p2_lease_contract(client):
    snapshot = _mock_snapshot()
    baseline = _evaluate(
        client,
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
    ).json()
    resp = _evaluate(
        client,
        params=_params_dict(daily_customers=0.0, average_order_value=0.0),
        snapshot=snapshot.to_dict(),
        channel_model={
            "enabled": True,
            "delivery_share": 0.4,
            "delivery_aov_multiplier": 1.1,
            "delivery_commission_rate": 0.2,
            "packaging_cost_per_order": 1.5,
            "cap_at_capacity": False,
        },
        seasonality={"enabled": True, "opening_month": 11},
        lease_contract={
            "enabled": True,
            "lease_term_months": 36,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
            "annual_escalation_rate": 0.05,
            "percentage_rent_rate": 0.0,
            "property_fee_per_month": 0.0,
            "annual_renewal_fee": 0.0,
            "mandatory_renovation_cycle_months": 0,
            "renovation_cost": 0.0,
            "deposit_refundable_at_end": True,
            "rent_free_covers_property": True,
            "discount_rate_annual": 0.08,
        },
        include_monte_carlo=False,
        include_cashflow=True,
        include_lifecycle=True,
    )
    assert resp.status_code == 200
    data = resp.json()
    extras = data["effective_params"]["extras"]
    assert extras["channel_model"]["enabled"] is True
    assert extras["seasonality"] == {"enabled": True, "opening_month": 11}
    assert extras["lease_contract"]["lease_term_months"] == 36
    # 启用外卖佣金/包材后月净利与纯堂食基线不同
    assert data["calc"]["monthly_net_profit"] != pytest.approx(
        baseline["calc"]["monthly_net_profit"]
    )
    timeline = data["cashflow_timeline"]
    assert isinstance(timeline, dict)
    assert timeline["opening_month"] == 11
    assert len(timeline["monthly_series"]) >= 12
    lifecycle = data["lifecycle"]
    assert lifecycle["enabled"] is True
    assert lifecycle["lease_term_months"] == 36
    assert "npv" in lifecycle


# ---------------------------------------------------------------------------
# screen（P2-1）
# ---------------------------------------------------------------------------


def _sample_sites():
    return flows.load_sample_candidates()


def test_calc_screen_ranks_two_to_ten_candidates_from_mock(client):
    sites = _sample_sites()
    assert len(sites) >= 2
    resp = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [s.to_dict() for s in sites],
            "profile": _profile_dict(),
            "params": _params_dict(daily_customers=0.0, average_order_value=0.0),
            "month": MONTH,
            "mode": "mock",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["evaluated_count"] == len(sites)
    assert data["warnings"] == []
    ranking = data["ranking"]
    assert len(ranking["candidates"]) == len(sites)
    assert {c["candidate_id"] for c in ranking["candidates"]} == {s.id for s in sites}
    assert [c["rank"] for c in ranking["candidates"]] == list(range(1, len(sites) + 1))
    assert ranking["pareto_frontier"] is not None
    assert ranking["disclaimer"]
    assert ranking["field_audit_priority"] is not None


def test_calc_screen_reuses_snapshot_cache_in_mcp_mode(client):
    sites = _sample_sites()
    provider = MockLocationProvider()
    cache = {
        s.id: provider.fetch_snapshot(s, MONTH).to_dict()
        for s in sites
    }
    resp = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [s.to_dict() for s in sites],
            "profile": _profile_dict(),
            "params": _params_dict(daily_customers=0.0, average_order_value=0.0),
            "month": MONTH,
            "mode": "mcp",
            "snapshot_cache": cache,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["evaluated_count"] == len(sites)

    # 真实 MCP 且无缓存 → 422 中文提示先在点位页查询缓存
    missing = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [s.to_dict() for s in sites],
            "profile": _profile_dict(),
            "params": _params_dict(),
            "month": MONTH,
            "mode": "mcp",
        },
    )
    assert missing.status_code == 422
    error = missing.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "尚无缓存快照" in error["message"]


def test_calc_screen_candidate_count_limits_and_field_audit_isolation(client):
    sites = _sample_sites()
    too_few = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [sites[0].to_dict()],
            "profile": _profile_dict(),
            "params": _params_dict(),
            "month": MONTH,
            "mode": "mock",
        },
    )
    assert too_few.status_code == 422
    assert "至少需要 2 个候选点" in too_few.json()["error"]["message"]

    too_many = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [sites[0].to_dict() for _ in range(11)],
            "profile": _profile_dict(),
            "params": _params_dict(),
            "month": MONTH,
            "mode": "mock",
        },
    )
    assert too_many.status_code == 422

    # 实地踩点只作用于 sites[0] 的快照；基础参数里携带的 field_audit 被剥离，不污染其它点位
    params_with_audit = _params_dict(
        extras={
            "defaults_used": True,
            "field_audit": {"property_checks": {"fire_safety": "fail_blocking"}},
        }
    )
    resp = client.post(
        "/api/v1/calc/screen",
        json={
            "sites": [s.to_dict() for s in sites],
            "profile": _profile_dict(),
            "params": params_with_audit,
            "month": MONTH,
            "mode": "mock",
            "field_audit": {
                "property_checks": {
                    "fire_safety": "pass",
                    "power_capacity": "pass",
                    "water_drainage": "pass",
                },
                "micro_exposure": {
                    "visibility_cone": 4.0,
                    "main_flow_side": 4.0,
                    "storefront_width_access": 4.0,
                    "sun_shade_side": 4.0,
                },
                "mode": "footfall_funnel",
                "daily_effective_footfall": 4200.0,
            },
        },
    )
    assert resp.status_code == 200
    ranking = resp.json()["ranking"]
    assert len(ranking["candidates"]) == 2
    by_id = {c["candidate_id"]: c for c in ranking["candidates"]}
    # 实地踩点只作用于 sites[0]（当前点位）的快照；基础参数中的硬伤被剥离，未污染任何候选点
    assert by_id[sites[0].id]["calibration"] == "field_audit"
    assert by_id[sites[1].id]["calibration"] != "field_audit"
    for cand in ranking["candidates"]:
        assert "PROPERTY_COMPLIANCE_BLOCK" not in (cand.get("risk_codes") or [])
