"""API 单测：/api/v1/plans 与 /api/v1/versions（版本库 / 对比 / 回退 / P2-3 实绩）。

全部离线 mock + tmp_path 隔离（见 tests/api/conftest.py），不访问外网、不污染 data/。
"""
from __future__ import annotations

import pytest

from ria.calc import compute
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.ui import flows

MONTH = "202609"


# ---------------------------------------------------------------------------
# 辅助：用真实 flows 生成可保存的版本载荷（绝不手写财务数字）
# ---------------------------------------------------------------------------


def _bundle(site_type: str = "mall") -> dict:
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {site.type: site for site in sites}
    site = by_type[site_type]
    snapshot = provider.fetch_snapshot(site, MONTH)
    plan = flows.quick_default_plan()
    profile = plan["profile"]
    params = plan["params"]
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    est = flows.estimate_revenue(snapshot, profile, params)
    outcome = flows.apply_rules(profile, params)
    calc = compute(
        outcome.params, profile, revenue_inputs=est.to_financial_inputs(), level="base"
    )
    return {
        "profile": profile.to_dict(),
        "params": params.to_dict(),
        "site": site.to_dict(),
        "snapshot": snapshot.to_dict(),
        "revenue": est.to_dict(),
        "calc": calc.to_dict(),
    }


def _save(client, *, label="测试版本", confirmed=False, plan_id=None, plan_name="成都春熙路奶茶店", **extra) -> dict:
    payload = {
        "plan_id": plan_id,
        "plan_name": plan_name,
        "label": label,
        "confirmed": confirmed,
        **_bundle(),
    }
    payload.update(extra)
    resp = client.post("/api/v1/versions", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _actual_body(month: str, revenue: float = 72000.0, **overrides) -> dict:
    body = {
        "month": month,
        "operating_days": 30.0,
        "actual_daily_customers": 120.0,
        "actual_aov": 20.0,
        "actual_monthly_revenue": revenue,
        "actual_monthly_total_cost": 60000.0,
        "actual_monthly_net_profit": revenue - 60000.0,
        "notes": "POS 导出",
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------------------
# 保存 / 列表 / 详情
# ---------------------------------------------------------------------------


def test_save_version_creates_plan_and_lists_versions(client):
    first = _save(client, label="初始方案")
    plan_id = first["plan_id"]
    version_v1 = first["version"]
    assert plan_id.startswith("plan-")
    assert version_v1["version_no"] == 1
    assert version_v1["status"] == "draft"
    assert version_v1["plan_id"] == plan_id
    assert version_v1["calc"] is not None
    assert version_v1["snapshot"]["is_mock"] is True

    second = _save(client, label="调价方案", confirmed=True, plan_id=plan_id)
    version_v2 = second["version"]
    assert second["plan_id"] == plan_id
    assert version_v2["version_no"] == 2
    assert version_v2["status"] == "confirmed"

    plans_resp = client.get("/api/v1/plans")
    assert plans_resp.status_code == 200
    plans_data = plans_resp.json()
    assert len(plans_data["plans"]) == 1
    plan = plans_data["plans"][0]
    assert plan["plan_id"] == plan_id
    assert plan["name"] == "成都春熙路奶茶店"
    assert plan["version_count"] == 2
    assert plan["latest_version_summary"]["version_no"] == 2
    assert plan["latest_version_summary"]["status"] == "confirmed"
    assert [v["version"]["version_no"] for v in plans_data["all_versions"]] == [1, 2]
    assert all(v["plan_name"] == "成都春熙路奶茶店" for v in plans_data["all_versions"])

    versions_resp = client.get(f"/api/v1/plans/{plan_id}/versions")
    assert versions_resp.status_code == 200
    versions_data = versions_resp.json()
    assert versions_data["plan"]["plan_id"] == plan_id
    assert [v["version_no"] for v in versions_data["versions"]] == [1, 2]
    summary = versions_data["versions"][0]
    assert summary["status_label"] == "草稿"
    assert summary["site_name"] == "示例·春熙路商圈商场店"
    assert summary["defaults_used"] is True
    assert summary["defaults_badge"]
    assert "初始投入" in summary["summary"]
    assert summary["initial_investment"] == pytest.approx(
        version_v1["calc"]["total_initial_investment"]
    )

    detail_resp = client.get(f"/api/v1/versions/{version_v1['version_id']}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["version"]["version_id"] == version_v1["version_id"]
    assert len(detail["parent_chain"]) == 1
    assert detail["actuals"] == []
    assert detail["actuals_review"] is None


def test_plans_and_versions_not_found_return_404_chinese(client):
    resp = client.get("/api/v1/plans/plan-does-not-exist/versions")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"
    assert "方案不存在" in resp.json()["error"]["message"]

    resp2 = client.get("/api/v1/versions/ver-does-not-exist")
    assert resp2.status_code == 404
    assert "版本不存在" in resp2.json()["error"]["message"]

    bad_save = client.post(
        "/api/v1/versions",
        json={"plan_id": "plan-does-not-exist", "plan_name": "无效方案", **_bundle()},
    )
    assert bad_save.status_code == 404
    assert bad_save.json()["error"]["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# 确认 / 应用门禁
# ---------------------------------------------------------------------------


def test_unconfirmed_apply_returns_409_confirmation_required(client):
    saved = _save(client, label="待确认草稿")
    plan_id = saved["plan_id"]
    vid = saved["version"]["version_id"]

    apply_resp = client.post(f"/api/v1/versions/{vid}/apply")
    assert apply_resp.status_code == 409
    error = apply_resp.json()["error"]
    assert error["code"] == "CONFIRMATION_REQUIRED"
    assert "尚未确认" in error["message"]
    assert error["hint"]
    assert error["field"] == "status"

    confirm_resp = client.post(f"/api/v1/versions/{vid}/confirm")
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["version"]["status"] == "confirmed"

    apply_ok = client.post(f"/api/v1/versions/{vid}/apply")
    assert apply_ok.status_code == 200
    applied = apply_ok.json()["version"]
    assert applied["status"] == "applied"
    assert applied["applied_at"]

    # 已应用版本不能再修改确认状态（422 中文）
    re_confirm = client.post(f"/api/v1/versions/{vid}/confirm")
    assert re_confirm.status_code == 422
    assert re_confirm.json()["error"]["code"] == "VALIDATION_ERROR"

    # 详情仍可读取，状态已应用
    detail = client.get(f"/api/v1/versions/{vid}").json()
    assert detail["version"]["status"] == "applied"
    assert detail["version"]["plan_id"] == plan_id

    missing_apply = client.post("/api/v1/versions/ver-missing/apply")
    assert missing_apply.status_code == 404
    assert missing_apply.json()["error"]["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# 回退 / 对比
# ---------------------------------------------------------------------------


def test_rollback_creates_new_version_and_keeps_history(client):
    first = _save(client, label="v1 初始")
    plan_id = first["plan_id"]
    v1 = first["version"]
    client.post(f"/api/v1/versions/{v1['version_id']}/confirm")
    client.post(f"/api/v1/versions/{v1['version_id']}/apply")
    second = _save(client, label="v2 改价", plan_id=plan_id)
    v2 = second["version"]

    rollback_resp = client.post(
        f"/api/v1/versions/{v1['version_id']}/rollback",
        json={"label": "回到 v1 参数"},
    )
    assert rollback_resp.status_code == 200
    rolled = rollback_resp.json()["version"]
    assert rolled["version_no"] == 3
    assert rolled["parent_version_id"] == v1["version_id"]
    assert rolled["status"] == "draft"
    assert "回退" in rolled["label"]
    assert rolled["notes"] == "回到 v1 参数"
    assert rolled["version_id"] not in (v1["version_id"], v2["version_id"])
    assert rolled["calc"]["monthly_net_profit"] == pytest.approx(
        v1["calc"]["monthly_net_profit"]
    )

    # 历史版本全部保留、未被改写
    versions = client.get(f"/api/v1/plans/{plan_id}/versions").json()["versions"]
    assert [v["version_no"] for v in versions] == [1, 2, 3]
    assert versions[0]["status"] == "applied"
    assert versions[1]["status"] == "draft"

    detail = client.get(f"/api/v1/versions/{rolled['version_id']}").json()
    chain_ids = [item["version_id"] for item in detail["parent_chain"]]
    assert chain_ids == [v1["version_id"], rolled["version_id"]]

    missing = client.post("/api/v1/versions/ver-missing/rollback", json={})
    assert missing.status_code == 404


def test_compare_versions_returns_table_and_validates_count(client):
    first = _save(client, label="基准方案")
    plan_id = first["plan_id"]
    v1 = first["version"]
    second = _save(client, label="优化方案", plan_id=plan_id, confirmed=True)
    v2 = second["version"]

    resp = client.post(
        "/api/v1/versions/compare",
        json={"version_ids": [v1["version_id"], v2["version_id"]]},
    )
    assert resp.status_code == 200
    data = resp.json()
    comparison = data["comparison"]
    assert len(comparison["columns"]) == 2
    assert comparison["columns"][0]["is_baseline"] is True
    assert comparison["baseline_index"] == 0
    assert isinstance(comparison["highlights"], list)
    assert isinstance(comparison["warnings"], list)
    assert any(row["key"] == "initial_investment" for row in comparison["rows"])

    table = data["table"]
    assert table["headers"][0] == "指标"
    assert any("（基准）" in header for header in table["headers"][1:])
    labels = [row[0] for row in table["rows"]]
    assert any("初始投入" in label for label in labels)
    assert any("较基准差值" in label for label in labels)

    too_few = client.post(
        "/api/v1/versions/compare", json={"version_ids": [v1["version_id"]]}
    )
    assert too_few.status_code == 422
    assert "2–3 个版本" in too_few.json()["error"]["message"]

    too_many = client.post(
        "/api/v1/versions/compare",
        json={"version_ids": [v1["version_id"], v2["version_id"], "x", "y"]},
    )
    assert too_many.status_code == 422

    missing = client.post(
        "/api/v1/versions/compare",
        json={"version_ids": [v1["version_id"], "ver-missing"]},
    )
    assert missing.status_code == 404


# ---------------------------------------------------------------------------
# P2-3 投后实绩
# ---------------------------------------------------------------------------


def test_actuals_record_duplicate_409_replace_review_and_delete(client):
    saved = _save(client, label="投后复盘版本", confirmed=True)
    vid = saved["version"]["version_id"]

    # 1) 首次录入
    first = client.post(f"/api/v1/versions/{vid}/actuals", json=_actual_body("202610"))
    assert first.status_code == 200
    first_data = first.json()
    actual = first_data["actual"]
    assert actual["month"] == "202610"
    assert actual["actual_monthly_revenue"] == pytest.approx(72000.0)
    assert len(first_data["actuals"]) == 1
    review1 = first_data["review"]
    assert review1["latest"]["actual"]["monthly_revenue"] == pytest.approx(72000.0)
    assert review1["latest"]["closed"] is True
    assert isinstance(review1["latest"]["predicted_profit"], float)
    assert review1["latest"]["diagnosis"]
    assert review1["empirical"]["n"] == 1
    assert review1["empirical"]["applied"] is False
    assert review1["empirical"]["confirmed"] is False

    # 2) 同月未勾选 replace → 409 DUPLICATE_RECORD 中文拦截
    dup = client.post(f"/api/v1/versions/{vid}/actuals", json=_actual_body("202610"))
    assert dup.status_code == 409
    error = dup.json()["error"]
    assert error["code"] == "DUPLICATE_RECORD"
    assert "已录入实绩" in error["message"]
    assert error["field"] == "month"

    # 3) replace=True 受控覆盖更新
    replaced = client.post(
        f"/api/v1/versions/{vid}/actuals",
        json=_actual_body("202610", revenue=78000.0, replace=True),
    )
    assert replaced.status_code == 200
    replaced_data = replaced.json()
    assert replaced_data["actual"]["actual_id"] == actual["actual_id"]
    assert replaced_data["actual"]["actual_monthly_revenue"] == pytest.approx(78000.0)
    assert len(replaced_data["actuals"]) == 1

    # 4) 继续累积到 3 条 → 经验贝叶斯建议可用（默认不生效）
    for month in ("202611", "202612"):
        resp = client.post(f"/api/v1/versions/{vid}/actuals", json=_actual_body(month))
        assert resp.status_code == 200
    review3 = resp.json()["review"]
    assert review3["empirical"]["n"] == 3
    assert review3["empirical"]["sufficient_for_suggestion"] is True
    assert review3["empirical"]["applied"] is False

    # 5) 详情与 GET /actuals 默认 confirmed_empirical=False（不自动生效）
    detail = client.get(f"/api/v1/versions/{vid}").json()
    assert len(detail["actuals"]) == 3
    assert detail["actuals_review"]["empirical"]["applied"] is False

    listed = client.get(f"/api/v1/versions/{vid}/actuals").json()
    assert len(listed["actuals"]) == 3
    assert listed["review"]["empirical"]["confirmed"] is False
    assert listed["review"]["empirical"]["applied"] is False

    listed_confirmed = client.get(
        f"/api/v1/versions/{vid}/actuals", params={"confirmed_empirical": "true"}
    ).json()
    empirical = listed_confirmed["review"]["empirical"]
    assert empirical["confirmed"] is True
    assert empirical["applied"] is True
    assert empirical["effective_factor"] == pytest.approx(empirical["suggested_factor"])

    # 6) 非法月份 → 422 中文
    bad_month = client.post(
        f"/api/v1/versions/{vid}/actuals", json=_actual_body("2026-10")
    )
    assert bad_month.status_code == 422
    assert "月份" in bad_month.json()["error"]["message"]

    # 7) 删除实绩
    aid = actual["actual_id"]
    deleted = client.delete(f"/api/v1/versions/{vid}/actuals/{aid}")
    assert deleted.status_code == 200
    deleted_data = deleted.json()
    assert deleted_data["deleted"] is True
    assert len(deleted_data["actuals"]) == 2
    assert deleted_data["review"]["empirical"]["n"] == 2

    deleted_again = client.delete(f"/api/v1/versions/{vid}/actuals/{aid}")
    assert deleted_again.status_code == 404
    assert "实绩记录不存在" in deleted_again.json()["error"]["message"]

    # 8) 一键转参考店（ReferenceStore 最高优先级校准）
    ref_resp = client.post(f"/api/v1/versions/{vid}/actuals/to-reference-store")
    assert ref_resp.status_code == 200
    reference_store = ref_resp.json()["reference_store"]
    assert reference_store["daily_customers"] > 0
    assert reference_store["traffic_index"] > 0
    assert reference_store["store_name"]
    assert reference_store["source"]["kind"] == "user"


def test_actuals_to_reference_store_requires_actuals(client):
    saved = _save(client, label="无实绩版本")
    vid = saved["version"]["version_id"]
    resp = client.post(f"/api/v1/versions/{vid}/actuals/to-reference-store")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "尚未录入" in resp.json()["error"]["message"] or "实绩" in resp.json()["error"]["message"]

    missing = client.post("/api/v1/versions/ver-missing/actuals/to-reference-store")
    assert missing.status_code == 404


def test_actuals_review_segments_contain_no_forbidden_absolute_words(client):
    saved = _save(client, label="复盘文案校验", confirmed=True)
    vid = saved["version"]["version_id"]
    resp = client.post(f"/api/v1/versions/{vid}/actuals", json=_actual_body("202610"))
    assert resp.status_code == 200
    review = resp.json()["review"]
    text_fields = [
        str(review["latest"].get("diagnosis") or ""),
        str(review["latest"].get("note") or ""),
        str(review["empirical"].get("note") or ""),
    ]
    joined = "".join(text_fields)
    hits = [word for word in FORBIDDEN_ABSOLUTE_WORDS if word in joined]
    assert hits == []
