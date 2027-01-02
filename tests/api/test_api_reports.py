"""API 单测：/api/v1/reports（报告构建 + RFC 5987 中文文件名下载）。

全部离线 mock + tmp_path 隔离（见 tests/api/conftest.py），不访问外网、不污染 data/。
"""
from __future__ import annotations

from urllib.parse import quote, unquote

import pytest

from ria.calc import compute
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.ui import flows

MONTH = "202609"


# ---------------------------------------------------------------------------
# 辅助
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


def _current_payload() -> dict:
    bundle = _bundle()
    return {
        **bundle,
        "candidate_sites": [],
        "assumptions": [],
        "confirmations": [],
        "pending_fields": [],
        "label": "当前测算（未保存）",
    }


def _save_version(
    client, *, label="报告测试版本", confirmed=True, plan_id=None
) -> dict:
    resp = client.post(
        "/api/v1/versions",
        json={
            "plan_id": plan_id,
            "plan_name": "成都春熙路奶茶店",
            "label": label,
            "confirmed": confirmed,
            **_bundle(),
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _actual_body(month: str, revenue: float = 72000.0) -> dict:
    return {
        "month": month,
        "operating_days": 30.0,
        "actual_daily_customers": 120.0,
        "actual_aov": 20.0,
        "actual_monthly_revenue": revenue,
        "actual_monthly_total_cost": 60000.0,
        "actual_monthly_net_profit": revenue - 60000.0,
        "notes": "POS 导出",
    }


def _site_ranking() -> dict:
    provider = MockLocationProvider()
    sites = flows.load_sample_candidates()
    snaps = [provider.fetch_snapshot(site, MONTH) for site in sites]
    plan = flows.quick_default_plan()
    profile = plan["profile"]
    params = plan["params"]
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    items = []
    for snap in snaps:
        par = flows.apply_field_audit_to_params(params, None)
        if snap.site.type:
            par.store_type = snap.site.type
        items.append((snap, par))
    return flows.screen_sites(items, profile)["site_ranking"]


def _forbidden_hits(text: str) -> list[str]:
    return [word for word in FORBIDDEN_ABSOLUTE_WORDS if word in (text or "")]


def _filename_from_disposition(header: str) -> str:
    assert "filename*=UTF-8''" in header
    encoded = header.split("filename*=UTF-8''", 1)[1].strip()
    return unquote(encoded)


# ---------------------------------------------------------------------------
# reports/build
# ---------------------------------------------------------------------------


def test_report_build_from_current_payload_returns_full_markdown(client):
    resp = client.post(
        "/api/v1/reports/build", json={"current_payload": _current_payload()}
    )
    assert resp.status_code == 200
    data = resp.json()

    report = data["report"]
    assert report["title"]
    assert report["generated_at"]
    assert report["sections"]
    assert data["source_label"] == "当前测算（未保存）"
    assert data["defaults_used"] is True
    assert data["calibration"] == "uncalibrated"
    assert data["key_metrics_rows"]
    assert all(len(row) == 4 for row in data["key_metrics_rows"])

    filename = data["filename"]
    assert filename.startswith("开店投资分析报告_示例·春熙路商圈商场店_")
    assert filename.endswith(".md")

    markdown = data["markdown"]
    assert "免责声明" in markdown
    assert "示例数据（mock" in markdown
    assert "不是人数" in markdown
    assert markdown == report["markdown"]
    assert report["meta"]["is_mock"] is True
    assert report["meta"]["defaults_used"] is True
    assert _forbidden_hits(markdown) == []


def test_report_build_validation_and_not_found(client):
    empty = client.post("/api/v1/reports/build", json={})
    assert empty.status_code == 422
    error = empty.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "没有可生成报告的测算结果" in error["message"]

    no_calc = client.post(
        "/api/v1/reports/build",
        json={"current_payload": {"profile": _bundle()["profile"], "params": _bundle()["params"]}},
    )
    assert no_calc.status_code == 422
    assert "测算结果" in no_calc.json()["error"]["message"]

    missing = client.post("/api/v1/reports/build", json={"version_id": "ver-missing"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert "版本不存在" in missing.json()["error"]["message"]


def test_report_build_from_version_with_comparison_ranking_and_actuals(client):
    first = _save_version(client, label="基准版本")
    plan_id = first["plan_id"]
    v1 = first["version"]
    second = _save_version(client, label="优化版本", plan_id=plan_id)
    v2 = second["version"]
    assert second["plan_id"] == plan_id

    svc = flows.plan_service()
    comparison = flows.compare_versions(svc, [v1["version_id"], v2["version_id"]]).to_dict()
    ranking = _site_ranking()

    for month in ("202610", "202611", "202612"):
        resp = client.post(
            f"/api/v1/versions/{v1['version_id']}/actuals", json=_actual_body(month)
        )
        assert resp.status_code == 200

    resp = client.post(
        "/api/v1/reports/build",
        json={
            "version_id": v1["version_id"],
            "include_compare": True,
            "comparison": comparison,
            "site_ranking": ranking,
            "confirmed_empirical": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    report = data["report"]
    markdown = data["markdown"]
    assert data["source_label"] == "基准版本"
    assert report["meta"]["has_comparison"] is True
    assert report["meta"]["site_ranking"] is not None
    assert report["meta"]["actuals_review"] is not None
    assert report["meta"]["actuals_review"]["empirical"]["applied"] is False
    assert "多候选点位综合筛选与帕累托前沿" in markdown
    assert "投后实绩复盘" in markdown
    assert "经验贝叶斯" in markdown
    assert _forbidden_hits(markdown) == []

    confirmed = client.post(
        "/api/v1/reports/build",
        json={
            "version_id": v1["version_id"],
            "site_ranking": ranking,
            "confirmed_empirical": True,
        },
    )
    assert confirmed.status_code == 200
    confirmed_data = confirmed.json()
    assert confirmed_data["report"]["meta"]["actuals_review"]["empirical"]["applied"] is True
    assert confirmed_data["report"]["meta"]["has_comparison"] is False
    assert _forbidden_hits(confirmed_data["markdown"]) == []


# ---------------------------------------------------------------------------
# reports/download
# ---------------------------------------------------------------------------


def test_report_download_returns_markdown_with_rfc5987_chinese_filename(client):
    built = client.post(
        "/api/v1/reports/build", json={"current_payload": _current_payload()}
    )
    assert built.status_code == 200
    built_data = built.json()
    expected_filename = built_data["filename"]
    expected_markdown = built_data["markdown"]

    resp = client.post(
        "/api/v1/reports/download", json={"current_payload": _current_payload()}
    )
    assert resp.status_code == 200
    content_type = resp.headers["content-type"]
    assert content_type.startswith("text/markdown")
    assert "charset=utf-8" in content_type.lower()
    disposition = resp.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''" in disposition
    assert f"filename*=UTF-8''{quote(expected_filename, safe='')}" in disposition
    assert _filename_from_disposition(disposition) == expected_filename
    assert resp.text == expected_markdown
    assert _forbidden_hits(resp.text) == []


def test_report_download_from_version_and_explicit_markdown(client):
    saved = _save_version(client, label="下载版本")
    vid = saved["version"]["version_id"]

    built = client.post("/api/v1/reports/build", json={"version_id": vid})
    assert built.status_code == 200
    expected_filename = built.json()["filename"]

    resp = client.post("/api/v1/reports/download", json={"version_id": vid})
    assert resp.status_code == 200
    assert _filename_from_disposition(resp.headers["content-disposition"]) == expected_filename
    assert resp.text == built.json()["markdown"]

    # 直接透传 markdown + 自定义中文文件名
    explicit = client.post(
        "/api/v1/reports/download",
        json={"filename": "我的开店报告.md", "markdown": "# 自定义报告\n\n不构成投资建议。"},
    )
    assert explicit.status_code == 200
    assert explicit.text == "# 自定义报告\n\n不构成投资建议。"
    assert _filename_from_disposition(explicit.headers["content-disposition"]) == "我的开店报告.md"

    missing = client.post("/api/v1/reports/download", json={"version_id": "ver-missing"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
