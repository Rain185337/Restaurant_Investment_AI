"""AppTest：对话开户（抽取、槽位卡片、待确认假设卡片、确认门禁、模式文案）。"""
from __future__ import annotations

from ria.agent.dialogue import confirm_fields
from ria.ui import display, flows
from tests.ui.helpers import (
    assert_clean,
    button_labels,
    new_app,
    run_dialogue_demo_sentence,
    texts,
)


def test_dialogue_view_shows_chinese_sections_mode_and_slots():
    at = new_app().run()
    assert_clean(at, "启动")

    page = texts(at)
    for keyword in (
        "当前抽取模式：规则抽取模式",
        "RIA_LLM_PROVIDER=none",
        "对话记录",
        "待确认假设卡片",
        "槽位卡片",
        "已确认",
        "待确认",
        "缺失",
        "生成方案（确认门禁）",
        "示例数据",
    ):
        assert keyword in page, f"对话视图缺少文案：{keyword}"
    assert "城市" in page and "商圈/区域" in page
    assert "dialogue_send" in button_labels(at)
    assert at.session_state["ria_state"].pending_confirmations() == []


def test_dialogue_demo_sentence_extracts_slots_and_renders_pending_card():
    at = new_app().run()
    run_dialogue_demo_sentence(at)

    state = at.session_state["ria_state"]
    assert state.slots["city"].value == "成都"
    assert state.slots["business_district"].value == "春熙路"
    assert state.slots["budget"].value == 300000.0
    assert state.slots["store_type"].status == "ai_inferred_unconfirmed"
    assert state.pending_confirmations() == ["store_type"]

    messages = at.session_state["ria_messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "user" and messages[0]["text"] == flows.DEMO_SENTENCE
    assert messages[1]["role"] == "assistant" and messages[1]["text"]

    page = texts(at)
    assert "当前抽取模式：规则抽取模式" in page
    assert "待确认假设卡片" in page
    assert "店型" in page
    assert "AI 推断待确认" in page
    assert "社区店" in page
    assert "月份：" in page
    assert "示例数据" in page  # 侧边栏离线声明 / 卡片来源标注
    labels = button_labels(at)
    assert labels.get("confirm_store_type") == "确认店型"
    assert labels.get("edit_confirm_store_type") == "编辑后确认店型"
    assert labels.get("reject_store_type") == "拒绝店型"
    # 待确认的店型不应计入已确认分组
    groups = display.slot_groups(state)
    assert "store_type" in {slot.field_id for slot in groups["pending"]}
    assert "store_type" not in {slot.field_id for slot in groups["confirmed"]}


def test_pending_cards_confirm_edit_reject_and_defaults_stay_pending():
    at = new_app().run()
    assert_clean(at, "启动")

    at.button(key="dialogue_suggest_defaults").click().run()
    assert_clean(at, "采用默认建议")
    state = at.session_state["ria_state"]
    pending = state.pending_confirmations()
    assert set(pending) == {
        "store_type",
        "area_sqm",
        "budget",
        "experience",
        "involvement",
        "risk_preference",
    }
    # 默认建议仍是待确认（不会直接进入 confirmed_payload）
    assert "budget" not in state.confirmed_payload()["fields"]
    page = texts(at)
    assert "已填入默认建议" in page
    assert "AI 推断待确认" in page

    # 编辑后确认：店型改为商场店（中文别名）
    at.text_input(key="edit_value_store_type").set_value("商场店").run()
    at.button(key="edit_confirm_store_type").click().run()
    assert_clean(at, "编辑后确认店型")
    state = at.session_state["ria_state"]
    assert state.slots["store_type"].status == "confirmed"
    assert state.slots["store_type"].value == "mall"
    assert "已编辑并确认「店型」" in texts(at)
    assert state.confirmations[-1].action == "edit"

    # 编辑后确认：金额中文单位「35 万」
    at.text_input(key="edit_value_budget").set_value("35 万").run()
    at.button(key="edit_confirm_budget").click().run()
    assert_clean(at, "编辑后确认预算")
    assert at.session_state["ria_state"].slots["budget"].value == 350000.0
    assert at.session_state["ria_state"].slots["budget"].status == "confirmed"

    # 确认：直接确认面积（默认值 40 ㎡）
    at.button(key="confirm_area_sqm").click().run()
    assert_clean(at, "确认面积")
    state = at.session_state["ria_state"]
    assert state.slots["area_sqm"].status == "confirmed"
    assert state.slots["area_sqm"].value == 40.0
    assert "已确认「面积（㎡）」" in texts(at)

    # 拒绝：经验退回缺失
    at.button(key="reject_experience").click().run()
    assert_clean(at, "拒绝经验")
    state = at.session_state["ria_state"]
    assert state.slots["experience"].status == "missing"
    assert state.slots["experience"].value is None
    assert "该槽位退回「缺失」" in texts(at)
    assert state.confirmations[-1].action == "reject"

    # 非法编辑值：中文报错且状态不变
    at.text_input(key="edit_value_risk_preference").set_value("火星偏好").run()
    at.button(key="edit_confirm_risk_preference").click().run()
    assert_clean(at, "非法编辑值")
    assert any("编辑后确认失败" in e.value for e in at.error)
    assert (
        at.session_state["ria_state"].slots["risk_preference"].status
        == "ai_inferred_unconfirmed"
    )


def test_generate_plan_gate_excludes_pending_values():
    at = new_app().run()
    run_dialogue_demo_sentence(at)

    # 未确认店型（AI 推断 community）→ 生成方案不得使用
    at.button(key="dialogue_generate_plan").click().run()
    assert_clean(at, "生成方案（含待确认）")
    assert at.session_state["ria_profile"].store_type is None
    assert at.session_state["ria_params"].store_type == ""
    assert at.session_state["ria_pending_fields"] == ["store_type"]
    page = texts(at)
    assert "已生成方案" in page
    assert "未纳入" in page
    assert "待确认" in page
    assert at.session_state["ria_plan_id"]

    # 确认后再生成 → 进入方案
    at.button(key="confirm_store_type").click().run()
    assert_clean(at, "确认店型")
    at.text_input(key="dialogue_input").set_value("还没想好品牌").run()
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "回答品牌")
    at.button(key="dialogue_generate_plan").click().run()
    assert_clean(at, "重新生成方案")
    assert at.session_state["ria_profile"].store_type == "community"
    assert at.session_state["ria_params"].store_type == "community"
    assert at.session_state["ria_profile"].brand == "待定"
    assert at.session_state["ria_pending_fields"] == []
    assert "已确认" in texts(at)


def test_generate_plan_uses_only_confirmed_payload_fields():
    at = new_app().run()
    run_dialogue_demo_sentence(at)
    state = at.session_state["ria_state"]
    assert "store_type" in state.pending_confirmations()
    # 用户在对话里再补一个待确认默认建议
    at.button(key="dialogue_suggest_defaults").click().run()
    assert_clean(at, "默认建议")
    at.button(key="dialogue_generate_plan").click().run()
    assert_clean(at, "生成方案")
    payload = at.session_state["ria_state"].confirmed_payload()
    params = at.session_state["ria_params"]
    # 待确认项不得进入成本参数
    if "monthly_manager_cost" in payload["cost_params"]:
        assert params.monthly_manager_cost == payload["cost_params"]["monthly_manager_cost"]
    for fid in at.session_state["ria_pending_fields"]:
        if fid == "store_type":
            assert params.store_type == ""
        if fid == "area_sqm":
            assert params.store_area == 40.0  # 来自旧的已确认面积/基线，不是待确认默认值覆盖
    assert at.session_state["ria_pending_fields"]


def test_dialogue_empty_input_and_reset():
    at = new_app().run()
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "空输入发送")
    assert any("请先输入内容" in w.value for w in at.warning)

    run_dialogue_demo_sentence(at)
    assert len(at.session_state["ria_messages"]) == 2
    at.button(key="dialogue_reset").click().run()
    assert_clean(at, "清空对话")
    assert at.session_state["ria_messages"] == []
    assert at.session_state["ria_state"].slots["city"].value is None
    assert "已清空对话" in texts(at)


def test_dialogue_view_ai_confirm_edit_via_handle_message_does_not_leak():
    # 纯服务层复核：确认后的槽位进入 confirmed_payload，待确认不会
    state = flows.create_conversation_state()
    state, _ = flows.send_message(state, flows.DEMO_SENTENCE)
    assert "store_type" not in state.confirmed_payload()["fields"]
    confirm_fields(state, ["store_type"])
    assert state.confirmed_payload()["fields"]["store_type"] == "community"
