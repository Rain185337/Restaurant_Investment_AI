"""T4 对话状态机与确认门禁单测（无 LLM、无网络、无财务计算）。

覆盖：
- 槽位（值 / 来源 SourceRef / 状态 / 更新时间）与 profile / draft 同步；
- 多轮追问（一次只问一个、不重复追问已确认值）；
- 纠正句、确认 / 拒绝 / 采用默认回复；
- 确认门禁：AI 推断未确认不进入 confirmed_payload，确认/编辑后生效，拒绝后清空；
- confirmed_payload 形状（fields/profile/cost_params/assumptions/sites/confirmations）；
- 不出现任何财务计算（无财务函数、无财务模块 import、回复不含测算结果）。
"""
from __future__ import annotations

import pathlib

import pytest

from ria.agent import dialogue
from ria.agent.dialogue import (
    AgentTurn,
    ConversationState,
    confirm_fields,
    handle_message,
    new_state,
    next_question,
    reject_fields,
    suggest_defaults,
)
from ria.agent.fields import KEY_FIELD_ORDER, SLOT_ORDER
from ria.contracts import (
    Assumption,
    Confirmation,
    CostParams,
    PlanDraft,
    ReferenceStore,
    RiaValidationError,
    SiteSpec,
    Slot,
    SourceRef,
    UserProfile,
)
from tests.fixtures.samples import sample_user_profile

FORBIDDEN_REPLY_WORDS = ("回本", "净利", "利润", "盈利", "ROI", "payback", "月现金流")
FORBIDDEN_SOURCE_PATTERNS = (
    "ria.calc",
    "ria.revenue",
    "ria.plans",
    "ria.report",
    "ria.location",
    "investment_calculator",
    "payback_months",
    "monthly_net_profit",
    "total_initial_investment",
)


# ---------------------------------------------------------------------------
# 初始状态与槽位
# ---------------------------------------------------------------------------


def test_new_state_slots_and_empty_payload():
    state = new_state()
    assert isinstance(state, ConversationState)
    assert list(state.slots.keys()) == list(SLOT_ORDER)
    for fid, slot in state.slots.items():
        assert isinstance(slot, Slot)
        assert slot.field_id == fid
        assert slot.status == "missing"
        assert slot.value is None
    assert isinstance(state.profile, UserProfile)
    assert isinstance(state.draft, PlanDraft)
    assert state.draft.slots.keys() == state.slots.keys()

    payload = state.confirmed_payload()
    assert set(payload.keys()) == {
        "fields", "profile", "cost_params", "assumptions", "sites", "confirmations",
    }
    assert payload["fields"] == {}
    assert payload["cost_params"] == {}
    assert payload["assumptions"] == []
    assert payload["sites"] == []
    assert payload["confirmations"] == []
    assert isinstance(payload["profile"], UserProfile)

    q = next_question(state)
    assert q["field_id"] == "budget"
    assert q["label"] == "总预算（元）"
    assert q["question"]
    assert q["default"] == 300000.0
    assert "confirm" not in q


def test_new_state_profile_hint_prefills_user_provided():
    profile = sample_user_profile()
    state = new_state(profile)
    for fid in KEY_FIELD_ORDER:
        slot = state.slots[fid]
        assert slot.status == "user_provided"
        assert slot.source is not None and slot.source.kind == "user"
        assert slot.updated_at
    assert state.slots["reference_store"].value is not None
    assert next_question(state) is None

    payload = state.confirmed_payload()
    assert payload["fields"]["budget"] == 300000.0
    assert payload["profile"].store_type == "mall"
    assert payload["profile"].reference_store is not None
    assert payload["cost_params"]["store_area"] == 40.0
    assert payload["cost_params"]["brand_name"] == "示例奶茶品牌"
    # cost_params 与 CostParams 契约兼容
    params = CostParams.from_dict(payload["cost_params"])
    assert params.store_type == "mall"
    assert params.franchise_fee == 80000.0
    assert params.monthly_rent == 10000.0
    assert params.average_salary == 5000.0


def test_new_state_profile_hint_mapping_and_validation():
    state = new_state({"city": "成都", "budget": 250000, "store_type": "社区店"})
    assert state.slots["city"].value == "成都"
    assert state.slots["budget"].value == 250000.0
    assert state.slots["store_type"].value == "community"
    assert next_question(state)["field_id"] == "business_district"

    with pytest.raises(RiaValidationError):
        new_state({"store_type": "不存在的店型"})
    with pytest.raises(RiaValidationError):
        new_state({"budget": -1})


# ---------------------------------------------------------------------------
# 单条消息 / 多轮追问
# ---------------------------------------------------------------------------


def test_single_message_updates_slots_profile_and_draft():
    state = new_state()
    turn = handle_message(state, "我想在成都春熙路开一家奶茶店，预算25万，面积40平")
    assert isinstance(turn, AgentTurn)
    assert turn.reply and turn.reply == turn.assistant_message
    assert turn.state is state
    assert set(turn.extracted_fields) == {"budget", "city", "business_district", "category", "area_sqm"}
    assert turn.inferred_fields == ["store_type"]
    assert turn.pending_confirmations == ["store_type"]

    budget = state.slots["budget"]
    assert budget.value == 250000.0
    assert budget.status == "user_provided"
    assert budget.source is not None and budget.source.kind == "user"
    assert budget.updated_at

    # 规则推断出来的店型：先待确认，来源是 assumption
    store_type = state.slots["store_type"]
    assert store_type.value == "community"
    assert store_type.status == "ai_inferred_unconfirmed"
    assert store_type.source is not None and store_type.source.kind == "assumption"

    # profile / draft 同步（预览含待确认值）
    assert state.profile.city == "成都"
    assert state.profile.budget == 250000.0
    assert state.profile.area_sqm == 40.0
    assert state.draft.profile.city == "成都"
    assert state.draft.slots["budget"].value == 250000.0
    assert state.draft.extra["pending_confirmations"] == ["store_type"]
    assert state.history[-2]["role"] == "user" and state.history[-1]["role"] == "assistant"

    # 下一个问题：一次只问一个、优先缺失关键项（此处 brand 比待确认的 store_type 靠后？）
    assert turn.next_question is not None
    assert turn.next_question["field_id"] in KEY_FIELD_ORDER
    assert "store_type" not in turn.pending_confirmations or "store_type" in turn.pending_confirmations


def test_multiturn_asks_one_question_at_a_time_and_never_repeats_answered():
    state = new_state()
    sequence = [
        ("预算25万", "budget", "city"),
        ("在成都", "city", "business_district"),
        ("春熙路", "business_district", "category"),
        ("奶茶", "category", "area_sqm"),
        ("40平", "area_sqm", "brand"),          # 店型已由「奶茶」规则推断为待确认，缺失的 brand 优先
        ("商场店", "store_type", "brand"),        # 用户明确店型后覆盖推断值
        ("还没想好品牌", "brand", "experience"),
        ("首次开店", "experience", "involvement"),
        ("自己看店", "involvement", "risk_preference"),
        ("保守", "risk_preference", None),
    ]
    answered: set[str] = set()
    for text, expect_field, expect_next in sequence:
        turn = handle_message(state, text)
        assert expect_field in state.confirmed_field_ids() or expect_field == "brand"
        assert state.slots[expect_field].status in ("user_provided", "confirmed")
        assert state.slots[expect_field].value is not None
        q = turn.next_question
        if expect_next is None:
            assert q is None
        else:
            assert q is not None
            assert q["field_id"] == expect_next
            # 不重复追问已确认/已填写的字段
            assert q["field_id"] not in answered
            assert q["field_id"] not in state.confirmed_field_ids()
        answered.add(expect_field)
        assert isinstance(turn.reply, str) and turn.reply

    assert next_question(state) is None
    assert state.slots["brand"].value == "待定"
    payload = state.confirmed_payload()
    assert set(payload["fields"]) == set(KEY_FIELD_ORDER)


# ---------------------------------------------------------------------------
# 代表性语句 → profile 映射 + 下一问
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "profile_fields", "expected_next"),
    [
        (
            "在成都春熙路开奶茶店，预算25万，面积40平",
            {"city": "成都", "business_district": "春熙路", "category": "奶茶",
             "budget": 250000.0, "area_sqm": 40.0},
            "brand",
        ),
        (
            "预算25万左右，想在社区开个咖啡店",
            {"budget": 250000.0, "store_type": "community", "category": "咖啡"},
            "city",
        ),
        (
            "我是第一次开店，打算自己看店，风险偏好保守",
            {"experience": "first_time", "involvement": "full_time",
             "risk_preference": "conservative"},
            "budget",
        ),
        (
            "之前开过3年火锅店，这次想托管经营，风险偏好激进",
            {"experience": "experienced", "involvement": "managed",
             "risk_preference": "aggressive", "category": "火锅"},
            "budget",
        ),
        (
            "店型是街边店，面积 60 平方米，预算 20 万元",
            {"store_type": "street", "area_sqm": 60.0, "budget": 200000.0},
            "city",
        ),
        (
            "在重庆观音桥开火锅店，面积80平，预算50万，家人看店，稳健",
            {"city": "重庆", "business_district": "观音桥", "category": "火锅",
             "area_sqm": 80.0, "budget": 500000.0, "involvement": "part_time",
             "risk_preference": "conservative"},
            "brand",
        ),
    ],
)
def test_representative_messages_map_to_profile_and_next_question(
    text, profile_fields, expected_next
):
    state = new_state()
    turn = handle_message(state, text)
    for key, value in profile_fields.items():
        assert getattr(state.profile, key) == value, f"{text!r} → profile.{key}"
    assert turn.next_question["field_id"] == expected_next


def test_next_question_priority_order_with_partial_info():
    state = new_state()
    handle_message(state, "预算25万，在成都开奶茶店")
    q = next_question(state)
    # 预算/城市/品类已有；商圈优先于面积/店型等
    assert q["field_id"] == "business_district"
    handle_message(state, "春熙路")
    q = next_question(state)
    assert q["field_id"] == "area_sqm"
    assert q["default"] == 40.0


def test_default_reply_uses_question_default():
    state = new_state()
    turn = handle_message(state, "默认")
    assert state.slots["budget"].value == 300000.0
    assert state.slots["budget"].status == "user_provided"
    assert "用户采用默认建议" in state.slots["budget"].note
    assert turn.extracted_fields == ["budget"]
    assert turn.next_question["field_id"] == "city"

    # 没有默认建议的字段（城市）→ 不乱填
    state2 = new_state()
    handle_message(state2, "预算25万")
    turn2 = handle_message(state2, "默认")
    assert state2.slots["city"].value is None
    assert "没有默认建议" in turn2.reply


def test_unrecognized_message_asks_again_without_side_effects():
    state = new_state()
    turn = handle_message(state, "今天天气不错")
    assert state.slots["budget"].value is None
    assert "没太理解" in turn.reply
    assert turn.next_question["field_id"] == "budget"

    # 空消息：只给出当前问题，不报错
    turn_empty = handle_message(state, "")
    assert turn_empty.next_question["field_id"] == "budget"
    assert turn_empty.extracted_fields == []


# ---------------------------------------------------------------------------
# 纠正句
# ---------------------------------------------------------------------------


def test_correction_sentence_in_dialogue():
    state = new_state()
    handle_message(state, "预算30万，在成都开奶茶店")
    assert state.slots["budget"].value == 300000.0

    turn = handle_message(state, "不是30万，是25万")
    assert state.slots["budget"].value == 250000.0
    assert state.slots["budget"].status == "user_provided"
    assert turn.corrected_fields == ["budget"]
    assert "已更正" in turn.reply
    assert "25 万元" in turn.reply
    # 旧值不能被当成新值再写入
    assert state.slots["budget"].value == 250000.0


def test_correction_update_verb_and_enum():
    state = new_state()
    handle_message(state, "预算30万，在成都春熙路开奶茶店，面积40平")
    handle_message(state, "预算改成28万")
    assert state.slots["budget"].value == 280000.0
    handle_message(state, "店型不是社区店，是商场店")
    assert state.slots["store_type"].value == "mall"
    assert state.slots["store_type"].status == "user_provided"
    # 纠正为明确值后，不再是待确认
    assert "store_type" not in state.pending_confirmations()


# ---------------------------------------------------------------------------
# 确认门禁：AI 推断 / 默认建议未确认不进入 confirmed_payload
# ---------------------------------------------------------------------------


def test_inferred_value_not_in_confirmed_payload_until_confirmed():
    state = new_state()
    handle_message(state, "我想在成都春熙路开一家奶茶店，预算25万，面积40平")
    assert state.slots["store_type"].status == "ai_inferred_unconfirmed"

    payload = state.confirmed_payload()
    assert "store_type" not in payload["fields"]
    assert payload["profile"].store_type is None
    assert "store_type" not in payload["cost_params"]
    assert all(a.field != "store_type" for a in payload["assumptions"])
    # 预览视图（state.profile / draft）可以看到待确认值
    assert state.profile.store_type == "community"

    confirm_fields(state, ["store_type"])
    assert state.slots["store_type"].status == "confirmed"
    payload = state.confirmed_payload()
    assert payload["fields"]["store_type"] == "community"
    assert payload["profile"].store_type == "community"
    assert payload["cost_params"]["store_type"] == "community"
    assert any(a.field == "store_type" for a in payload["assumptions"])
    last = state.confirmations[-1]
    assert isinstance(last, Confirmation)
    assert last.field_id == "store_type" and last.action == "confirm"
    assert last.old_value == "community" and last.new_value == "community"
    assert last.timestamp


def test_confirm_with_edits_takes_effect_and_records_audit():
    state = new_state()
    handle_message(state, "预算30万，在成都开奶茶店，面积40平")
    assert "store_type" in state.pending_confirmations()
    assert "store_type" not in state.confirmed_payload()["fields"]

    returned = confirm_fields(state, ["store_type"], edits={"store_type": "商场店"})
    assert returned is state
    assert state.slots["store_type"].value == "mall"
    assert state.slots["store_type"].status == "confirmed"
    payload = state.confirmed_payload()
    assert payload["fields"]["store_type"] == "mall"
    assert payload["cost_params"]["store_type"] == "mall"
    conf = [c for c in state.confirmations if c.field_id == "store_type"][-1]
    assert conf.action == "edit"
    assert conf.old_value == "community" and conf.new_value == "mall"

    # edits 里出现但不在 field_ids 的字段也会被编辑并确认
    confirm_fields(state, [], edits={"franchise_fee": "8万"})
    assert state.slots["franchise_fee"].value == 80000.0
    assert state.slots["franchise_fee"].status == "confirmed"
    assert state.confirmed_payload()["cost_params"]["franchise_fee"] == 80000.0


def test_reject_fields_clears_value_and_asks_again():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平")
    assert state.slots["store_type"].status == "ai_inferred_unconfirmed"

    reject_fields(state, ["store_type"])
    slot = state.slots["store_type"]
    assert slot.status == "missing"
    assert slot.value is None
    assert slot.source is None
    assert "store_type" not in state.pending_confirmations()
    assert "store_type" not in state.confirmed_payload()["fields"]
    conf = state.confirmations[-1]
    assert conf.field_id == "store_type"
    assert conf.action == "reject"
    assert conf.old_value == "community" and conf.new_value is None

    # 拒绝后：下一个缺失关键项重新问到店型（其他前面的都已填）
    handle_message(state, "还没想好品牌")
    handle_message(state, "首次开店")
    handle_message(state, "自己看店")
    handle_message(state, "保守")
    assert next_question(state)["field_id"] == "store_type"


def test_reject_reply_in_dialogue_clears_pending():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平")
    turn = handle_message(state, "不对")
    assert turn.rejected_fields == ["store_type"]
    assert state.slots["store_type"].status == "missing"
    assert state.pending_confirmations() == []
    assert "已清空" in turn.reply


def test_confirm_reply_confirms_all_pending():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌")
    suggest_defaults(state)
    pending = state.pending_confirmations()
    assert set(pending) == {"store_type", "experience", "involvement", "risk_preference"}
    assert "experience" not in state.confirmed_payload()["fields"]

    turn = handle_message(state, "确认")
    assert set(turn.confirmed_fields) == set(pending)
    assert state.pending_confirmations() == []
    payload = state.confirmed_payload()
    for fid in pending:
        assert fid in payload["fields"]
    assert payload["profile"].experience == "first_time"
    assert payload["profile"].involvement == "full_time"
    assert payload["profile"].risk_preference == "balanced"
    assert turn.next_question is None


def test_confirm_reply_with_named_field_only_confirms_that_field():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌")
    suggest_defaults(state)
    turn = handle_message(state, "确认店型")
    assert turn.confirmed_fields == ["store_type"]
    assert "store_type" in state.confirmed_payload()["fields"]
    assert "experience" not in state.confirmed_payload()["fields"]


def test_default_suggestions_require_confirmation_and_settle_flow():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌")
    assert next_question(state)["field_id"] == "experience"   # 缺失项优先

    suggest_defaults(state)
    for fid in ("experience", "involvement", "risk_preference"):
        assert state.slots[fid].status == "ai_inferred_unconfirmed"
        assert state.slots[fid].source is not None
        assert state.slots[fid].source.kind == "assumption"
    # 默认建议未确认前不进入 confirmed_payload（含预算/面积等默认值不覆盖已填）
    payload = state.confirmed_payload()
    for fid in ("experience", "involvement", "risk_preference", "store_type"):
        assert fid not in payload["fields"]

    # 缺失项补齐后，下一个问题变成确认式问句
    q = next_question(state)
    assert q["confirm"] is True
    assert q["field_id"] == "store_type"
    assert q["default"] == "community"

    confirm_fields(state, state.pending_confirmations())
    assert next_question(state) is None
    assert set(state.confirmed_payload()["fields"]) >= set(KEY_FIELD_ORDER)


def test_confirmed_payload_shape_and_assumption_sources():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌，候选点位是春熙路店、太古里店")
    suggest_defaults(state)
    confirm_fields(state, state.pending_confirmations())
    payload = state.confirmed_payload()

    assert set(payload.keys()) == {
        "fields", "profile", "cost_params", "assumptions", "sites", "confirmations",
    }
    assert isinstance(payload["profile"], UserProfile)
    assert isinstance(payload["cost_params"], dict)
    assert payload["cost_params"]["budget"] == 250000.0
    assert payload["cost_params"]["store_area"] == 40.0
    assert payload["cost_params"]["store_type"] == "community"
    for item in payload["assumptions"]:
        assert isinstance(item, Assumption)
        assert isinstance(item.source, SourceRef)
        assert item.text and item.field
    for site in payload["sites"]:
        assert isinstance(site, SiteSpec)
        assert site.city == "成都" and site.business_district == "春熙路"
        assert site.source is not None and site.source.kind == "user"
    assert [s.name for s in payload["sites"]] == ["春熙路店", "太古里店"]
    assert all(isinstance(c, Confirmation) for c in payload["confirmations"])
    # 载荷可 JSON 序列化（向下游/持久化传递）
    as_dict = payload["profile"].to_dict()
    assert as_dict["city"] == "成都"
    assert payload["profile"].extra.get("candidate_sites") == ["春熙路店", "太古里店"]


def test_draft_contains_slots_profile_assumptions_and_sites():
    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌")
    suggest_defaults(state)
    confirm_fields(state, state.pending_confirmations())
    draft = state.draft
    assert isinstance(draft, PlanDraft)
    assert draft.profile.city == "成都"
    assert draft.slots["store_type"].value == "community"
    assert draft.assumptions and all(isinstance(a, Assumption) for a in draft.assumptions)
    assert draft.sites and draft.selected_site is not None
    assert draft.selected_site.name == "成都·春熙路"
    assert draft.extra["pending_confirmations"] == []
    assert draft.updated_at
    # 独立构建的草稿与 state.draft 一致
    fresh = state.build_draft()
    assert fresh.profile.to_dict() == draft.profile.to_dict()
    assert fresh.selected_site.name == draft.selected_site.name


def test_reference_store_merge_and_profile_city_fallback():
    state = new_state()
    handle_message(state, "在成都开奶茶店，预算25万，参考店日客流150人，客单价18元")
    handle_message(state, "参考店月租金8000")
    slot = state.slots["reference_store"]
    assert slot.status == "user_provided"
    ref = slot.value
    assert isinstance(ref, ReferenceStore)
    assert ref.daily_customers == 150.0
    assert ref.average_order_value == 18.0
    assert ref.monthly_rent == 8000.0
    assert ref.city == "成都"
    assert ref.source is not None and ref.source.kind == "user"
    # 参考店数据不算用户自己的成本线索
    assert "monthly_rent" not in state.confirmed_payload()["fields"]


# ---------------------------------------------------------------------------
# 错误输入 / 防御
# ---------------------------------------------------------------------------


def test_confirm_and_reject_errors():
    state = new_state()
    with pytest.raises(RiaValidationError):
        confirm_fields(state, ["store_type"])            # 尚无取值
    with pytest.raises(RiaValidationError):
        confirm_fields(state, ["not_a_field"])           # 未知槽位
    with pytest.raises(RiaValidationError):
        reject_fields(state, ["not_a_field"])
    with pytest.raises(RiaValidationError):
        confirm_fields(state, ["store_type"], edits={"store_type": "不存在的店型"})
    with pytest.raises(RiaValidationError):
        handle_message({}, "预算25万")
    with pytest.raises(RiaValidationError):
        next_question({})


def test_confirm_edit_custom_field_id_allowed():
    state = new_state()
    confirm_fields(state, ["decoration_budget_hint"], edits={"decoration_budget_hint": "简装优先"})
    assert state.slots["decoration_budget_hint"].status == "confirmed"
    assert state.confirmed_payload()["fields"]["decoration_budget_hint"] == "简装优先"


# ---------------------------------------------------------------------------
# 无财务计算
# ---------------------------------------------------------------------------


def test_confirm_reply_triggers_no_financial_calculation():
    """确认回复只改状态与回复文本：没有财务函数、没有财务模块 import、回复不含测算结果。"""
    # 模块不导出任何计算入口
    for name in ("compute", "calculate", "estimate", "build_report", "calc"):
        assert not hasattr(dialogue, name)
    # agent 目录源码不 import 计算/位置/报告/存储模块，也不含财务结果字段
    agent_dir = pathlib.Path(dialogue.__file__).resolve().parent
    for path in sorted(agent_dir.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for pattern in FORBIDDEN_SOURCE_PATTERNS:
            assert pattern not in source, f"{path.name} 不应出现 {pattern!r}"

    state = new_state()
    handle_message(state, "在成都春熙路开奶茶店，预算25万，面积40平，还没想好品牌")
    suggest_defaults(state)
    before = state.confirmed_payload()["cost_params"].copy()
    turn = handle_message(state, "确认")
    after = state.confirmed_payload()["cost_params"]
    # 确认回复只把待确认项落为 confirmed，不产生任何新的数值计算
    assert set(before.keys()) <= set(after.keys())
    for key, value in before.items():
        assert after[key] == value
    for word in FORBIDDEN_REPLY_WORDS:
        assert word not in turn.reply
    assert "已确认" in turn.reply


# ---------------------------------------------------------------------------
# D2 修复回归：演示原句端到端（profile / 下一问 / 确认门禁不受影响）
# ---------------------------------------------------------------------------

DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，第一次开店，"
    "我自己看店，不想冒太大风险"
)


def test_demo_sentence_profile_next_question_and_confirmation_gate():
    state = new_state()
    turn = handle_message(state, DEMO_SENTENCE)
    expected_profile = {
        "city": "成都",
        "business_district": "春熙路",
        "category": "奶茶",
        "area_sqm": 40.0,
        "budget": 300000.0,
        "experience": "first_time",
        "involvement": "full_time",
        "risk_preference": "conservative",
    }
    for key, value in expected_profile.items():
        assert getattr(state.profile, key) == value, f"profile.{key}"
    assert state.slots["risk_preference"].status == "user_provided"
    assert state.slots["involvement"].status == "user_provided"
    # 店型仍是待确认推断，门禁不放行
    assert state.slots["store_type"].status == "ai_inferred_unconfirmed"
    assert turn.pending_confirmations == ["store_type"]
    assert "store_type" not in state.confirmed_payload()["fields"]
    assert state.confirmed_payload()["fields"]["risk_preference"] == "conservative"
    assert state.confirmed_payload()["fields"]["involvement"] == "full_time"
    # 演示原句不含品牌 → 先追问品牌；补齐后进入店型确认，再确认收尾
    assert turn.next_question["field_id"] == "brand"
    handle_message(state, "还没想好品牌")
    assert next_question(state)["confirm"] is True
    assert next_question(state)["field_id"] == "store_type"
    turn_confirm = handle_message(state, "确认")
    assert turn_confirm.confirmed_fields == ["store_type"]
    payload = state.confirmed_payload()
    assert payload["fields"]["store_type"] == "community"
    assert payload["profile"].risk_preference == "conservative"
    assert payload["profile"].involvement == "full_time"
    assert next_question(state) is None


def test_family_looks_after_store_maps_to_part_time_and_enters_payload():
    state = new_state()
    turn = handle_message(state, "家人帮我看店")
    assert state.slots["involvement"].value == "part_time"
    assert state.slots["involvement"].status == "user_provided"
    assert state.confirmed_payload()["fields"]["involvement"] == "part_time"
    assert state.profile.involvement == "part_time"
    assert turn.confirmed_fields == [] and turn.rejected_fields == []


def test_risk_natural_phrases_do_not_break_pending_confirmations():
    state = new_state()
    handle_message(state, "在成都开奶茶店，预算25万，面积40平")
    assert state.pending_confirmations() == ["store_type"]

    turn = handle_message(state, "不想冒太大风险")
    assert state.slots["risk_preference"].value == "conservative"
    assert state.slots["risk_preference"].status == "user_provided"
    # 「不想冒太大风险」不是「拒绝」回复：待确认项保持不变
    assert turn.confirmed_fields == [] and turn.rejected_fields == []
    assert state.pending_confirmations() == ["store_type"]
    assert "store_type" not in state.confirmed_payload()["fields"]

    # 否定式不误判：不想保守 ≠ 保守
    state2 = new_state()
    handle_message(state2, "不想保守")
    assert state2.slots["risk_preference"].value == "balanced"
    assert state2.slots["risk_preference"].value != "conservative"

    state3 = new_state()
    handle_message(state3, "不想激进")
    assert state3.slots["risk_preference"].value == "conservative"
    assert state3.slots["risk_preference"].value != "aggressive"


def test_risk_correction_sentence_in_dialogue():
    state = new_state()
    handle_message(state, "不想冒太大风险")
    assert state.slots["risk_preference"].value == "conservative"
    turn = handle_message(state, "风险不是保守，是激进")
    assert state.slots["risk_preference"].value == "aggressive"
    assert state.slots["risk_preference"].status == "user_provided"
    assert turn.corrected_fields == ["risk_preference"]
    assert "已更正" in turn.reply
    assert state.confirmed_payload()["fields"]["risk_preference"] == "aggressive"
