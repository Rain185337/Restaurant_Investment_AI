"""P2-3 SQLite store_actuals 持久化、校验、级联与向后兼容单测（P2-AC-5）。"""
from __future__ import annotations

from pathlib import Path

import pytest

from ria.contracts import RiaNotFoundError, RiaValidationError, UserProfile
from ria.plans import schema
from ria.plans.service import PlanService


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


@pytest.fixture
def svc(tmp_path: Path) -> PlanService:
    return PlanService(tmp_path / "ria-actuals.db")


def _setup_version(svc: PlanService):
    plan_id = svc.create_plan("实绩方案", category="奶茶")
    version = svc.save_version(plan_id, label="v1", profile=UserProfile(category="奶茶"))
    return plan_id, version


def _actual(**overrides):
    values = dict(
        month="202609",
        actual_daily_customers=100.0,
        actual_aov=18.0,
        actual_monthly_revenue=54000.0,
        actual_monthly_total_cost=45000.0,
        actual_monthly_net_profit=9000.0,
    )
    values.update(overrides)
    return values


def test_schema_store_actuals_idempotent_and_existing_tables_intact(tmp_path: Path):
    db = tmp_path / "schema.db"
    schema.init_schema(db)
    schema.init_schema(db)  # 幂等
    svc = PlanService(db)
    pid = svc.create_plan("旧功能方案")
    v = svc.save_version(pid, label="v1")
    assert svc.get_plan(pid)["version_count"] == 1
    assert v.version_id.startswith("ver-")
    with schema.session(db) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert {"plans", "versions", "confirmations", "store_actuals"} <= tables
    cols = schema.SCHEMA_SQL
    for name in (
        "actual_id", "plan_id", "version_id", "month", "operating_days",
        "actual_daily_customers", "actual_aov", "actual_monthly_revenue",
        "actual_delivery_share", "actual_material_cost", "actual_fixed_cost",
        "actual_monthly_total_cost", "actual_monthly_net_profit", "notes",
        "created_at", "extra_json",
    ):
        assert name in cols


def test_record_list_filter_and_order(svc: PlanService):
    plan_id, v = _setup_version(svc)
    a2 = svc.record_actual(
        plan_id=plan_id,
        version_id=v.version_id,
        month="202611",
        actual_daily_customers=110,
        actual_aov=19,
        actual_monthly_revenue=62700,
        actual_monthly_total_cost=48000,
        actual_monthly_net_profit=14700,
        operating_days=28.5,
        actual_delivery_share=0.35,
        actual_material_cost=20000,
        actual_fixed_cost=25000,
        notes="十一月",
        extra={"pos": "A"},
    )
    a1 = svc.record_actual(
        plan_id=plan_id, version_id=v.version_id, **_actual(month="202609")
    )
    assert a1["actual_id"].startswith("act-")
    assert a1["month"] == "202609" and a1["extra"] == {}
    assert a2["operating_days"] == pytest.approx(28.5)
    assert a2["actual_delivery_share"] == pytest.approx(0.35)
    assert a2["actual_material_cost"] == pytest.approx(20000.0)
    assert a2["actual_fixed_cost"] == pytest.approx(25000.0)
    assert a2["notes"] == "十一月" and a2["extra"] == {"pos": "A"}
    assert a2["created_at"]
    listed = svc.list_actuals(plan_id=plan_id)
    assert [r["month"] for r in listed] == ["202609", "202611"]
    assert [r["actual_id"] for r in svc.list_actuals(version_id=v.version_id)] == [
        a1["actual_id"], a2["actual_id"]
    ]
    assert len(svc.list_actuals()) == 2
    assert svc.list_actuals(plan_id="plan-missing") == []
    # 非法筛选参数
    with pytest.raises(RiaValidationError):
        svc.list_actuals(plan_id="  ")
    with pytest.raises(RiaValidationError):
        svc.list_actuals(version_id="")


def test_duplicate_month_rejected_and_replace_updates_in_place(svc: PlanService):
    plan_id, v = _setup_version(svc)
    first = svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual())
    with pytest.raises(RiaValidationError) as exc:
        svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual())
    assert _has_chinese(str(exc.value))
    assert "已录入" in str(exc.value)
    updated = svc.record_actual(
        **{
            **_actual(),
            "plan_id": plan_id,
            "version_id": v.version_id,
            "replace": True,
            "actual_monthly_revenue": 60000.0,
            "actual_monthly_net_profit": 12000.0,
            "notes": "修正",
        }
    )
    assert updated["actual_id"] == first["actual_id"]
    assert updated["created_at"] == first["created_at"]
    assert updated["actual_monthly_revenue"] == pytest.approx(60000.0)
    assert updated["actual_monthly_net_profit"] == pytest.approx(12000.0)
    assert updated["notes"] == "修正"
    assert len(svc.list_actuals(plan_id=plan_id)) == 1


def test_record_missing_plan_or_version_or_mismatch(svc: PlanService):
    plan_id, v = _setup_version(svc)
    other_plan = svc.create_plan("另一个方案")
    with pytest.raises(RiaNotFoundError):
        svc.record_actual(plan_id="plan-missing", version_id=v.version_id, **_actual())
    with pytest.raises(RiaNotFoundError):
        svc.record_actual(plan_id=plan_id, version_id="ver-missing", **_actual())
    with pytest.raises(RiaValidationError) as exc:
        svc.record_actual(plan_id=other_plan, version_id=v.version_id, **_actual())
    assert "不属于方案" in str(exc.value)


def test_record_validation_errors_chinese(svc: PlanService):
    plan_id, v = _setup_version(svc)
    base = dict(plan_id=plan_id, version_id=v.version_id, **_actual())
    bad_cases = [
        {"plan_id": "  "},
        {"version_id": ""},
        {"month": "2026-09"},
        {"month": "202613"},
        {"month": "abcdef"},
        {"operating_days": 0},
        {"operating_days": "bad"},
        {"actual_daily_customers": -1},
        {"actual_aov": "bad"},
        {"actual_monthly_revenue": -5},
        {"actual_monthly_total_cost": True},
        {"actual_monthly_net_profit": float("nan")},
        {"actual_delivery_share": 1.5},
        {"actual_delivery_share": -0.1},
        {"actual_fixed_cost": "bad"},
        {"actual_material_cost": float("inf")},
        {"extra": ["not", "dict"]},
        {"actual_monthly_revenue": None},
    ]
    for override in bad_cases:
        args = {**base, **override}
        with pytest.raises(RiaValidationError) as exc:
            svc.record_actual(**args)
        assert _has_chinese(str(exc.value)), override
    # actual_id 冲突与空删除
    aid = "act-fixed"
    svc.record_actual(plan_id=plan_id, version_id=v.version_id, actual_id=aid, **_actual(month="202609"))
    with pytest.raises(RiaValidationError) as exc:
        svc.record_actual(plan_id=plan_id, version_id=v.version_id, actual_id=aid, **_actual(month="202610"))
    assert "已存在" in str(exc.value)
    with pytest.raises(RiaValidationError):
        svc.delete_actual("   ")


def test_delete_actual_and_not_found(svc: PlanService):
    plan_id, v = _setup_version(svc)
    rec = svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual())
    assert svc.delete_actual(rec["actual_id"]) is True
    assert svc.list_actuals(plan_id=plan_id) == []
    with pytest.raises(RiaNotFoundError) as exc:
        svc.delete_actual(rec["actual_id"])
    assert "实绩记录不存在" in str(exc.value)


def test_delete_plan_cascades_actuals_and_versions(tmp_path: Path, svc: PlanService):
    plan_id, v = _setup_version(svc)
    svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual(month="202609"))
    svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual(month="202610"))
    assert len(svc.list_actuals(plan_id=plan_id)) == 2
    with schema.session(svc.db_path, immediate=True) as conn:
        conn.execute("DELETE FROM plans WHERE plan_id = ?", (plan_id,))
    assert svc.list_actuals(plan_id=plan_id) == []
    with schema.session(svc.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM store_actuals").fetchone()[0] == 0


def test_actuals_do_not_break_old_version_roundtrip(svc: PlanService):
    plan_id, v = _setup_version(svc)
    svc.record_actual(plan_id=plan_id, version_id=v.version_id, **_actual())
    versions = svc.list_versions(plan_id)
    assert len(versions) == 1 and versions[0].version_id == v.version_id
    assert svc.get_version(v.version_id).label == "v1"
    # 新版本与回退不受实绩表影响
    v2 = svc.save_version(plan_id, label="v2", parent_version_id=v.version_id)
    assert v2.version_no == 2
    assert len(svc.list_actuals(version_id=v.version_id)) == 1
    assert svc.list_actuals(version_id=v2.version_id) == []


def test_record_actual_optional_fields_can_be_none_or_zero(svc: PlanService):
    plan_id, v = _setup_version(svc)
    rec = svc.record_actual(
        plan_id=plan_id,
        version_id=v.version_id,
        month="202612",
        actual_daily_customers=0,
        actual_aov=0,
        actual_monthly_revenue=0,
        actual_monthly_total_cost=0,
        actual_monthly_net_profit=-1000,
        operating_days=30,
        actual_delivery_share=None,
        actual_material_cost=None,
        actual_fixed_cost=None,
        notes=None,
        extra=None,
    )
    assert rec["actual_daily_customers"] == 0.0
    assert rec["actual_monthly_net_profit"] == pytest.approx(-1000.0)
    assert rec["actual_delivery_share"] is None
    assert rec["notes"] == ""
