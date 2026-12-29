"""T5 方案库单测：PlanService 持久化、版本号、确认/应用审计、回退、环境路径。

全部使用 tmp_path 临时数据库，不触碰 data/ria.db，不访问网络。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from ria.contracts import (
    Confirmation,
    PlanVersion,
    RiaNotFoundError,
    RiaValidationError,
    UserProfile,
)
from ria.plans import schema
from ria.plans.service import PlanService
from tests.fixtures.samples import (
    sample_calc_result,
    sample_calc_result_community,
    sample_cost_params,
    sample_cost_params_community,
    sample_revenue_estimate,
    sample_site_spec_community,
    sample_site_spec_mall,
    sample_snapshot_mall,
    sample_user_profile,
)


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


@pytest.fixture
def svc(tmp_path: Path) -> PlanService:
    return PlanService(tmp_path / "ria-plans.db")


# ---------------------------------------------------------------------------
# schema / 数据库路径
# ---------------------------------------------------------------------------


def test_schema_dumps_prefers_to_dict_and_is_stable():
    calc = sample_calc_result()
    first = schema.dumps(calc)
    second = schema.dumps(sample_calc_result())
    assert first == second
    assert '"monthly_net_profit":17150.0' in first
    data = schema.loads(first)
    assert data["monthly_net_profit"] == 17150.0
    assert data["sources"][0]["kind"] == "user"
    assert schema.loads(None, "默认值") == "默认值"
    assert schema.loads("", None) is None


def test_resolve_db_path_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("RIA_DB_PATH", raising=False)
    assert schema.resolve_db_path(None) == Path("data/ria.db")
    env_db = tmp_path / "env" / "ria.db"
    monkeypatch.setenv("RIA_DB_PATH", str(env_db))
    assert schema.resolve_db_path(None) == env_db
    explicit = tmp_path / "explicit.db"
    assert schema.resolve_db_path(explicit) == explicit

    env_svc = PlanService()
    assert env_svc.db_path == env_db
    plan_id = env_svc.create_plan("环境变量库方案")
    assert env_db.exists()
    assert env_svc.get_plan(plan_id)["name"] == "环境变量库方案"

    explicit_svc = PlanService(explicit)
    assert explicit_svc.db_path == explicit
    assert explicit.exists()
    assert explicit_svc.list_plans() == []


def test_init_creates_missing_parent_directories(tmp_path: Path):
    db_path = tmp_path / "deep" / "nested" / "ria.db"
    svc = PlanService(db_path)
    assert db_path.exists()
    assert svc.list_plans() == []


# ---------------------------------------------------------------------------
# 方案
# ---------------------------------------------------------------------------


def test_create_list_get_plan(svc: PlanService):
    assert svc.list_plans() == []
    assert svc.get_plan("plan-missing") is None

    plan_a = svc.create_plan("商场店方案", category="奶茶", brand="示例奶茶品牌", notes="首选")
    plan_b = svc.create_plan("  社区店方案  ", category="奶茶", brand="示例奶茶品牌")

    assert plan_a.startswith("plan-") and plan_b.startswith("plan-")
    assert plan_a != plan_b

    plans = svc.list_plans()
    assert [p["plan_id"] for p in plans] == [plan_a, plan_b]
    assert plans[0]["name"] == "商场店方案"
    assert plans[0]["category"] == "奶茶"
    assert plans[0]["brand"] == "示例奶茶品牌"
    assert plans[0]["notes"] == "首选"
    assert plans[1]["name"] == "社区店方案"
    assert plans[0]["version_count"] == 0
    assert plans[0]["created_at"] and plans[0]["updated_at"]

    plan = svc.get_plan(plan_a)
    assert plan["plan_id"] == plan_a
    assert plan["version_count"] == 0

    with pytest.raises(RiaValidationError) as excinfo:
        svc.create_plan("   ")
    assert _has_chinese(str(excinfo.value))


# ---------------------------------------------------------------------------
# 保存 → 读回
# ---------------------------------------------------------------------------


def test_save_and_read_back_contract_objects(svc: PlanService):
    plan_id = svc.create_plan("商场店方案", category="奶茶", brand="示例奶茶品牌")
    profile = sample_user_profile()
    site = sample_site_spec_mall()
    community = sample_site_spec_community()
    snapshot = sample_snapshot_mall()
    params = sample_cost_params()
    revenue = sample_revenue_estimate()
    calc = sample_calc_result()

    saved = svc.save_version(
        plan_id,
        label="v1 商场店",
        profile=profile,
        site=site,
        candidate_sites=[site, community],
        snapshot=snapshot,
        params=params,
        assumptions=revenue.assumptions,
        revenue=revenue,
        calc=calc,
        notes="首版",
        extra={"ticket": "T5", "round": 2},
    )
    assert isinstance(saved, PlanVersion)
    assert saved.version_no == 1
    assert saved.plan_id == plan_id
    assert saved.label == "v1 商场店"
    assert saved.status == "draft"
    assert saved.parent_version_id is None
    assert saved.applied_at is None
    assert saved.created_at
    assert saved.confirmations == []
    assert saved.version_id.startswith("ver-")

    loaded = svc.get_version(saved.version_id)
    assert loaded is not None
    assert loaded.to_dict() == saved.to_dict()

    # 嵌套契约对象往返一致：UserProfile / SiteSnapshot / CostParams / RevenueEstimate / CalcResult
    assert loaded.profile.to_dict() == profile.to_dict()
    assert loaded.site.to_dict() == site.to_dict()
    assert [s.id for s in loaded.candidate_sites] == [site.id, community.id]
    assert loaded.snapshot.to_dict() == snapshot.to_dict()
    assert loaded.params.to_dict() == params.to_dict()
    assert [a.to_dict() for a in loaded.assumptions] == [a.to_dict() for a in revenue.assumptions]
    assert loaded.revenue.to_dict() == revenue.to_dict()
    assert loaded.calc.to_dict() == calc.to_dict()

    # SourceRef 保留（含 mock 标记与来源参数）
    assert loaded.snapshot.is_mock is True
    assert len(loaded.snapshot.sources) == len(snapshot.sources)
    assert loaded.snapshot.sources[0].kind == "mcp"
    assert loaded.snapshot.sources[0].is_mock is True
    assert loaded.snapshot.sources[0].tool == snapshot.sources[0].tool
    assert loaded.calc.sources[0].kind == "user"
    assert loaded.revenue.monthly_revenue.source.kind == "assumption"
    # 区间 / 情景等嵌套值一致
    assert loaded.calc.monthly_revenue_range.to_dict() == calc.monthly_revenue_range.to_dict()
    assert loaded.calc.scenarios["pessimistic"].monthly_net_profit == 5324.0
    assert loaded.extra == {"ticket": "T5", "round": 2}
    assert loaded.notes == "首版"

    plan = svc.get_plan(plan_id)
    assert plan["version_count"] == 1


def test_save_accepts_dict_payloads_and_normalizes(svc: PlanService):
    plan_id = svc.create_plan("字典入参方案")
    profile = sample_user_profile()
    site = sample_site_spec_mall()
    snapshot = sample_snapshot_mall()
    params = sample_cost_params()
    revenue = sample_revenue_estimate()
    calc = sample_calc_result()

    saved = svc.save_version(
        plan_id,
        profile=profile.to_dict(),
        site=site.to_dict(),
        candidate_sites=[site.to_dict()],
        snapshot=snapshot.to_dict(),
        params=params.to_dict(),
        assumptions=[a.to_dict() for a in revenue.assumptions],
        revenue=revenue.to_dict(),
        calc=calc.to_dict(),
        extra={"origin": "dict"},
    )
    loaded = svc.get_version(saved.version_id)
    assert isinstance(loaded.profile, UserProfile)
    assert loaded.profile.to_dict() == profile.to_dict()
    assert loaded.site.to_dict() == site.to_dict()
    assert loaded.snapshot.to_dict() == snapshot.to_dict()
    assert loaded.params.to_dict() == params.to_dict()
    assert loaded.revenue.to_dict() == revenue.to_dict()
    assert loaded.calc.to_dict() == calc.to_dict()
    assert loaded.extra == {"origin": "dict"}
    # 未提供的字段保持空默认
    assert loaded.assumptions[0].to_dict() == revenue.assumptions[0].to_dict()


def test_save_defaults_when_only_required_fields(svc: PlanService):
    plan_id = svc.create_plan("极简版本方案")
    saved = svc.save_version(plan_id)
    loaded = svc.get_version(saved.version_id)
    assert loaded.to_dict() == saved.to_dict()
    assert loaded.profile.to_dict() == UserProfile().to_dict()
    assert loaded.site is None
    assert loaded.candidate_sites == []
    assert loaded.snapshot is None
    assert loaded.params is None
    assert loaded.revenue is None
    assert loaded.calc is None
    assert loaded.assumptions == []
    assert loaded.extra == {}
    assert loaded.label == ""
    assert loaded.status == "draft"


def test_timestamps_are_fresh_on_save(svc: PlanService, monkeypatch: pytest.MonkeyPatch):
    plan_id = svc.create_plan("时间戳方案")
    monkeypatch.setattr("ria.plans.service.now_iso", lambda: "2030-01-01T00:00:00+08:00")
    v1 = svc.save_version(plan_id)
    assert v1.created_at == "2030-01-01T00:00:00+08:00"
    monkeypatch.setattr("ria.plans.service.now_iso", lambda: "2030-01-02T00:00:00+08:00")
    v2 = svc.save_version(plan_id)
    assert v2.created_at == "2030-01-02T00:00:00+08:00"
    assert svc.get_plan(plan_id)["updated_at"] == "2030-01-02T00:00:00+08:00"
    assert svc.get_version(v1.version_id).created_at == "2030-01-01T00:00:00+08:00"


# ---------------------------------------------------------------------------
# 版本号 / 列表 / 隔离 / 持久化重开
# ---------------------------------------------------------------------------


def test_version_no_increments_and_list_versions(svc: PlanService):
    plan_id = svc.create_plan("多版本方案")
    v1 = svc.save_version(plan_id, label="初版", calc=sample_calc_result())
    v2 = svc.save_version(plan_id, label="调价版", calc=sample_calc_result_community())
    v3 = svc.save_version(plan_id, label="回退前")

    assert [v1.version_no, v2.version_no, v3.version_no] == [1, 2, 3]
    assert len({v1.version_id, v2.version_id, v3.version_id}) == 3

    versions = svc.list_versions(plan_id)
    assert [v.version_no for v in versions] == [1, 2, 3]
    assert [v.version_id for v in versions] == [v1.version_id, v2.version_id, v3.version_id]
    assert [v.label for v in versions] == ["初版", "调价版", "回退前"]
    assert svc.get_plan(plan_id)["version_count"] == 3


def test_version_no_is_scoped_per_plan(svc: PlanService):
    plan_a = svc.create_plan("方案A")
    plan_b = svc.create_plan("方案B")
    a1 = svc.save_version(plan_a)
    a2 = svc.save_version(plan_a)
    b1 = svc.save_version(plan_b)
    assert [a1.version_no, a2.version_no] == [1, 2]
    assert b1.version_no == 1
    assert [v.version_id for v in svc.list_versions(plan_a)] == [
        a1.version_id,
        a2.version_id,
    ]


def test_versions_do_not_share_state(svc: PlanService):
    plan_id = svc.create_plan("隔离方案")
    calc = sample_calc_result()
    v1 = svc.save_version(
        plan_id, calc=calc, params=sample_cost_params(), site=sample_site_spec_mall()
    )
    v2 = svc.save_version(
        plan_id,
        calc=sample_calc_result_community(),
        params=sample_cost_params_community(),
        site=sample_site_spec_community(),
    )

    # 保存后修改入参对象，不影响库内数据
    calc.monthly_net_profit = 123.0
    loaded1 = svc.get_version(v1.version_id)
    loaded2 = svc.get_version(v2.version_id)
    assert loaded1.calc is not loaded2.calc
    assert loaded1.calc.monthly_net_profit == 17150.0
    assert loaded2.calc.monthly_net_profit == 20720.0
    assert loaded1.calc.total_initial_investment == 305000.0
    assert loaded2.calc.total_initial_investment == 236000.0
    assert loaded1.params.to_dict() == sample_cost_params().to_dict()
    assert loaded2.params.to_dict() == sample_cost_params_community().to_dict()

    # 读取后修改对象，不影响再次读取与其它版本
    loaded1.calc.monthly_net_profit = 999.0
    loaded1.site.name = "被改名的点位"
    again1 = svc.get_version(v1.version_id)
    again2 = svc.get_version(v2.version_id)
    assert again1.calc.monthly_net_profit == 17150.0
    assert again1.site.name == sample_site_spec_mall().name
    assert again2.calc.monthly_net_profit == 20720.0
    assert again2.site.name == sample_site_spec_community().name


def test_new_instance_reopens_database(tmp_path: Path):
    db_path = tmp_path / "shared" / "ria.db"
    svc1 = PlanService(db_path)
    plan_id = svc1.create_plan("重开方案", category="快餐")
    saved = svc1.save_version(
        plan_id,
        label="v1",
        profile=sample_user_profile(),
        snapshot=sample_snapshot_mall(),
        calc=sample_calc_result(),
        confirmed=True,
    )

    svc2 = PlanService(db_path)
    loaded_plan = svc2.get_plan(plan_id)
    assert loaded_plan["name"] == "重开方案"
    assert loaded_plan["version_count"] == 1
    loaded_version = svc2.get_version(saved.version_id)
    assert loaded_version.to_dict() == saved.to_dict()
    assert loaded_version.calc.monthly_net_profit == 17150.0
    assert [c.action for c in svc2.list_confirmations(saved.version_id)] == ["confirm"]
    # 新实例继续追加版本，version_no 接着递增
    v2 = svc2.save_version(plan_id)
    assert v2.version_no == 2
    assert [v.version_no for v in svc1.list_versions(plan_id)] == [1, 2]


# ---------------------------------------------------------------------------
# 不存在 / 非法输入
# ---------------------------------------------------------------------------


def test_missing_plan_and_version_raise_not_found(svc: PlanService):
    plan_id = svc.create_plan("存在方案")
    version = svc.save_version(plan_id, calc=sample_calc_result())
    other_plan = svc.create_plan("另一个方案")

    assert svc.get_plan("plan-missing") is None
    assert svc.get_version("ver-missing") is None

    with pytest.raises(RiaNotFoundError):
        svc.save_version("plan-missing", calc=sample_calc_result())
    with pytest.raises(RiaNotFoundError):
        svc.list_versions("plan-missing")
    with pytest.raises(RiaNotFoundError):
        svc.confirm_version("ver-missing")
    with pytest.raises(RiaNotFoundError):
        svc.apply_version("ver-missing")
    with pytest.raises(RiaNotFoundError):
        svc.rollback(plan_id, "ver-missing")
    with pytest.raises(RiaNotFoundError):
        svc.rollback("plan-missing", version.version_id)
    with pytest.raises(RiaNotFoundError):
        svc.save_version(plan_id, parent_version_id="ver-missing")
    with pytest.raises(RiaNotFoundError):
        svc.compare([version.version_id, "ver-missing"])

    # 父版本属于其它方案 → 校验错误
    other_version = svc.save_version(other_plan)
    with pytest.raises(RiaValidationError) as excinfo:
        svc.save_version(plan_id, parent_version_id=other_version.version_id)
    assert _has_chinese(str(excinfo.value))


def test_invalid_argument_types_raise_validation_error(svc: PlanService):
    plan_id = svc.create_plan("校验方案")
    with pytest.raises(RiaValidationError) as excinfo:
        svc.save_version(plan_id, profile="不是画像")
    assert _has_chinese(str(excinfo.value))
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, candidate_sites="不是列表")
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, assumptions="不是列表")
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, confirmations="不是列表")
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, extra="不是字典")
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, calc="不是测算结果")
    with pytest.raises(RiaValidationError):
        svc.save_version(plan_id, confirmations=["不是确认记录"])
    assert svc.list_versions(plan_id) == []


# ---------------------------------------------------------------------------
# 确认审计
# ---------------------------------------------------------------------------


def test_confirm_version_marks_confirmed_and_audits(svc: PlanService):
    plan_id = svc.create_plan("确认方案")
    saved = svc.save_version(
        plan_id,
        calc=sample_calc_result(),
        confirmations=[
            Confirmation(
                field_id="daily_customers",
                action="confirm",
                old_value=150.0,
                new_value=150.0,
                note="用户确认日客流",
            )
        ],
    )
    assert saved.status == "draft"
    assert len(saved.confirmations) == 1
    assert saved.confirmations[0].version_id == saved.version_id
    assert saved.confirmations[0].timestamp

    confirmed = svc.confirm_version(saved.version_id)
    assert confirmed.status == "confirmed"
    assert confirmed.is_confirmed is True
    assert confirmed.applied_at is None
    assert len(confirmed.confirmations) == 2
    status_audit = confirmed.confirmations[-1]
    assert status_audit.action == "confirm"
    assert status_audit.old_value == "draft"
    assert status_audit.new_value == "confirmed"
    assert status_audit.version_id == saved.version_id

    rows = svc.list_confirmations(saved.version_id)
    assert [r.action for r in rows] == ["confirm", "confirm"]
    assert rows[0].field_id == "daily_customers"
    assert rows[0].old_value == 150.0 and rows[0].new_value == 150.0
    assert rows[0].note == "用户确认日客流"
    assert rows[1].old_value == "draft" and rows[1].new_value == "confirmed"

    # 重复确认幂等：不重复写状态审计
    again = svc.confirm_version(saved.version_id)
    assert again.status == "confirmed"
    assert len(again.confirmations) == 2
    assert len(svc.list_confirmations(saved.version_id)) == 2

    # 确认时补写字段级确认
    extra = svc.confirm_version(
        saved.version_id,
        confirmations=[
            Confirmation(
                field_id="monthly_rent",
                action="edit",
                old_value=10000.0,
                new_value=9500.0,
                note="租金谈定",
            )
        ],
    )
    assert extra.status == "confirmed"
    assert len(extra.confirmations) == 3
    rows = svc.list_confirmations(saved.version_id)
    assert rows[-1].field_id == "monthly_rent"
    assert rows[-1].action == "edit"
    assert rows[-1].new_value == 9500.0


def test_save_with_confirmed_true_writes_audit(svc: PlanService):
    plan_id = svc.create_plan("保存即确认方案")
    saved = svc.save_version(plan_id, calc=sample_calc_result(), confirmed=True)
    assert saved.status == "confirmed"
    assert len(saved.confirmations) == 1
    audit = saved.confirmations[0]
    assert audit.action == "confirm"
    assert audit.old_value == "draft"
    assert audit.new_value == "confirmed"
    assert audit.version_id == saved.version_id

    rows = svc.list_confirmations(saved.version_id)
    assert len(rows) == 1
    assert rows[0].version_id == saved.version_id
    assert rows[0].timestamp
    loaded = svc.get_version(saved.version_id)
    assert loaded.status == "confirmed"
    assert loaded.confirmations[0].to_dict() == audit.to_dict()


def test_list_confirmations_across_versions(svc: PlanService):
    plan_id = svc.create_plan("跨版本审计方案")
    v1 = svc.save_version(plan_id, confirmed=True)
    v2 = svc.save_version(plan_id)
    svc.confirm_version(v2.version_id)

    all_rows = svc.list_confirmations()
    assert len(all_rows) == 2
    assert [r.version_id for r in all_rows] == [v1.version_id, v2.version_id]
    assert [c.version_id for c in svc.list_confirmations(v1.version_id)] == [v1.version_id]
    assert svc.list_confirmations("ver-without-audit") == []


# ---------------------------------------------------------------------------
# 应用
# ---------------------------------------------------------------------------


def test_apply_unconfirmed_version_is_rejected(svc: PlanService):
    plan_id = svc.create_plan("未确认方案")
    draft = svc.save_version(plan_id, calc=sample_calc_result())

    with pytest.raises(RiaValidationError) as excinfo:
        svc.apply_version(draft.version_id)
    message = str(excinfo.value)
    assert "确认" in message
    assert _has_chinese(message)

    unchanged = svc.get_version(draft.version_id)
    assert unchanged.status == "draft"
    assert unchanged.applied_at is None
    assert svc.list_confirmations() == []


def test_apply_confirmed_version_succeeds_and_audits(svc: PlanService):
    plan_id = svc.create_plan("应用方案")
    saved = svc.save_version(plan_id, calc=sample_calc_result(), confirmed=True)

    applied = svc.apply_version(saved.version_id)
    assert applied.status == "applied"
    assert applied.is_confirmed is True
    assert applied.applied_at is not None
    apply_audits = [c for c in applied.confirmations if c.action == "apply"]
    assert len(apply_audits) == 1
    audit = apply_audits[0]
    assert audit.version_id == saved.version_id
    assert audit.old_value == "confirmed"
    assert audit.new_value == "applied"

    rows = svc.list_confirmations(saved.version_id)
    assert [r.action for r in rows] == ["confirm", "apply"]
    assert rows[-1].version_id == saved.version_id
    assert rows[-1].timestamp == applied.applied_at

    # 带自定义确认信息的再次应用：仍写 action="apply" 审计
    reapplied = svc.apply_version(
        saved.version_id,
        Confirmation(
            field_id="final_check",
            action="confirm",
            note="负责人复核通过",
            actor="owner",
        ),
    )
    assert reapplied.status == "applied"
    rows = svc.list_confirmations(saved.version_id)
    assert len(rows) == 3
    last = rows[-1]
    assert last.action == "apply"
    assert last.field_id == "final_check"
    assert last.note == "负责人复核通过"
    assert last.actor == "owner"
    assert last.version_id == saved.version_id

    # 已应用版本不能再 confirm
    with pytest.raises(RiaValidationError) as excinfo:
        svc.confirm_version(saved.version_id)
    assert _has_chinese(str(excinfo.value))


def test_apply_accepts_mapping_confirmation(svc: PlanService):
    plan_id = svc.create_plan("字典确认应用方案")
    saved = svc.save_version(plan_id)
    svc.confirm_version(saved.version_id)
    applied = svc.apply_version(
        saved.version_id, {"field_id": "ready", "note": "可以应用", "actor": "user"}
    )
    assert applied.status == "applied"
    last = svc.list_confirmations(saved.version_id)[-1]
    assert last.action == "apply"
    assert last.field_id == "ready"
    assert last.note == "可以应用"


# ---------------------------------------------------------------------------
# 回退
# ---------------------------------------------------------------------------


def test_rollback_copies_content_into_new_version(svc: PlanService):
    plan_id = svc.create_plan("回退方案")
    v1 = svc.save_version(
        plan_id,
        label="商场店初版",
        profile=sample_user_profile(),
        site=sample_site_spec_mall(),
        candidate_sites=[sample_site_spec_mall(), sample_site_spec_community()],
        snapshot=sample_snapshot_mall(),
        params=sample_cost_params(),
        assumptions=sample_revenue_estimate().assumptions,
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result(),
        notes="原始说明",
        extra={"source": "rollback-test"},
        confirmed=True,
    )
    v2 = svc.save_version(
        plan_id,
        label="社区店试验版",
        site=sample_site_spec_community(),
        params=sample_cost_params_community(),
        calc=sample_calc_result_community(),
    )
    v1_before = svc.get_version(v1.version_id).to_dict()
    v2_before = svc.get_version(v2.version_id).to_dict()

    rolled = svc.rollback(plan_id, v1.version_id, reason="回到商场店方案")
    assert rolled.version_no == 3
    assert rolled.version_id not in {v1.version_id, v2.version_id}
    assert rolled.parent_version_id == v1.version_id
    assert rolled.status == "draft"
    assert rolled.applied_at is None
    assert rolled.label == f"{v1.label}（回退）"
    assert rolled.notes == "回到商场店方案"
    assert rolled.created_at

    # 内容完整复制（除版本号/ID/父版本/标签/备注/状态/确认记录外一致）
    source = svc.get_version(v1.version_id)
    assert rolled.profile.to_dict() == source.profile.to_dict()
    assert rolled.site.to_dict() == source.site.to_dict()
    assert [s.to_dict() for s in rolled.candidate_sites] == [
        s.to_dict() for s in source.candidate_sites
    ]
    assert rolled.snapshot.to_dict() == source.snapshot.to_dict()
    assert rolled.params.to_dict() == source.params.to_dict()
    assert [a.to_dict() for a in rolled.assumptions] == [
        a.to_dict() for a in source.assumptions
    ]
    assert rolled.revenue.to_dict() == source.revenue.to_dict()
    assert rolled.calc.to_dict() == source.calc.to_dict()
    assert rolled.extra == source.extra
    assert rolled.confirmations == []

    # 历史仍在且未被改写
    assert [v.version_no for v in svc.list_versions(plan_id)] == [1, 2, 3]
    assert svc.get_version(v1.version_id).to_dict() == v1_before
    assert svc.get_version(v2.version_id).to_dict() == v2_before

    # 父子链可追溯，且可继续对回退版本再回退
    chained = svc.rollback(plan_id, rolled.version_id)
    assert chained.version_no == 4
    assert chained.parent_version_id == rolled.version_id
    assert chained.notes == rolled.notes  # 未给 reason 时沿用来源版本备注
    assert len(svc.list_versions(plan_id)) == 4


def test_rollback_with_new_timestamp(svc: PlanService, monkeypatch: pytest.MonkeyPatch):
    plan_id = svc.create_plan("回退时间戳方案")
    v1 = svc.save_version(plan_id, calc=sample_calc_result())
    monkeypatch.setattr("ria.plans.service.now_iso", lambda: "2030-05-01T12:00:00+08:00")
    rolled = svc.rollback(plan_id, v1.version_id, reason="回退")
    assert rolled.created_at == "2030-05-01T12:00:00+08:00"
    assert rolled.created_at != v1.created_at
    assert svc.get_version(v1.version_id).created_at == v1.created_at


def test_rollback_confirmed_writes_audit(svc: PlanService):
    plan_id = svc.create_plan("回退即确认方案")
    v1 = svc.save_version(plan_id, label="稳定版", calc=sample_calc_result(), confirmed=True)
    svc.apply_version(v1.version_id)

    rolled = svc.rollback(plan_id, v1.version_id, reason="线上版回退", confirmed=True)
    assert rolled.status == "confirmed"
    assert rolled.parent_version_id == v1.version_id
    assert len(rolled.confirmations) == 1
    audit = rolled.confirmations[0]
    assert audit.action == "confirm"
    assert audit.old_value == "draft"
    assert audit.new_value == "confirmed"
    assert "回退自" in audit.note and "线上版回退" in audit.note
    rows = svc.list_confirmations(rolled.version_id)
    assert len(rows) == 1
    assert rows[0].action == "confirm"
    # 回退版本可直接应用（status=confirmed）
    applied = svc.apply_version(rolled.version_id)
    assert applied.status == "applied"
    # 原版本仍是 applied，未被改写
    assert svc.get_version(v1.version_id).status == "applied"


def test_rollback_rejects_version_of_other_plan(svc: PlanService):
    plan_a = svc.create_plan("方案A")
    plan_b = svc.create_plan("方案B")
    version_b = svc.save_version(plan_b, calc=sample_calc_result_community())

    with pytest.raises(RiaValidationError) as excinfo:
        svc.rollback(plan_a, version_b.version_id)
    assert _has_chinese(str(excinfo.value))
    assert svc.list_versions(plan_a) == []
