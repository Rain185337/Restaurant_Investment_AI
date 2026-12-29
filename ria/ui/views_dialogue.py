"""视图 1：对话开户（中文聊天 → 槽位卡片 → 待确认假设卡片 → 生成方案）。"""
from __future__ import annotations

from typing import Any

import streamlit as st

from ria.agent.dialogue import next_question
from ria.agent.fields import format_value
from ria.contracts import SLOT_STATUS_LABELS, RiaValidationError, ReferenceStore
from ria.ui import display, flows, widgets

_VIEW = flows.VIEW_NAMES[0]


# ---------------------------------------------------------------------------
# 回调（在页面重跑前执行；可安全改写控件值）
# ---------------------------------------------------------------------------


def _cb_fill_demo() -> None:
    st.session_state["dialogue_input"] = flows.DEMO_SENTENCE


def _cb_send() -> None:
    text = str(st.session_state.get("dialogue_input") or "").strip()
    if not text:
        widgets.push_flash("warning", "请先输入内容，再点击「发送」。")
        return
    state = st.session_state.get("ria_state")
    try:
        new_state, turn = flows.send_message(state, text)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"对话处理失败：{exc}")
        return
    st.session_state["ria_state"] = new_state
    st.session_state["ria_last_turn"] = turn
    messages = list(st.session_state.get("ria_messages") or [])
    messages.append({"role": "user", "text": text})
    messages.append({"role": "assistant", "text": turn.reply or "（本轮无回复文本）"})
    st.session_state["ria_messages"] = messages
    st.session_state["dialogue_input"] = ""


def _cb_reset() -> None:
    st.session_state["ria_state"] = flows.create_conversation_state()
    st.session_state["ria_messages"] = []
    st.session_state["ria_last_turn"] = None
    st.session_state["dialogue_input"] = ""
    # 清空当前方案状态（点位快照与已保存版本保留，可重新生成新方案）
    for key, value in (
        ("ria_generated", False),
        ("ria_plan_id", None),
        ("ria_plan_name", ""),
        ("ria_profile", None),
        ("ria_params", None),
        ("ria_assumptions", []),
        ("ria_sites_confirmed", []),
        ("ria_confirmations", []),
        ("ria_pending_fields", []),
        ("ria_template_label", ""),
        ("ria_template_detail", None),
        ("ria_template_assumptions", []),
        ("ria_revenue", None),
        ("ria_calc", None),
        ("ria_profile_rules", None),
        ("ria_report", None),
        ("ria_compare_result", None),
        ("calc_defaults_confirmed", False),
    ):
        st.session_state[key] = value
    widgets.push_flash("info", "已清空对话与当前方案状态（点位快照与已保存版本保留）。")


def _cb_suggest_defaults() -> None:
    state = st.session_state.get("ria_state")
    try:
        state = flows.suggest_slot_defaults(state)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"填入默认建议失败：{exc}")
        return
    st.session_state["ria_state"] = state
    pending = list(state.pending_confirmations())
    if pending:
        labels = "、".join((state.slots[fid].label or fid) for fid in pending)
        widgets.push_flash(
            "info",
            f"已填入默认建议：{labels}（状态均为「AI 推断待确认」，请逐项确认 / 编辑 / 拒绝）。",
        )
        messages = list(st.session_state.get("ria_messages") or [])
        messages.append(
            {"role": "assistant", "text": "已按默认建议补齐缺失项（待确认），请逐项确认或修改。"}
        )
        st.session_state["ria_messages"] = messages
    else:
        widgets.push_flash("info", "当前没有可默认填充的缺失项。")


def _cb_confirm(field_id: str) -> None:
    state = st.session_state.get("ria_state")
    try:
        state = flows.confirm_slot(state, field_id)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"确认失败：{exc}")
        return
    st.session_state["ria_state"] = state
    slot = state.slots.get(field_id)
    label = slot.label if slot is not None else field_id
    value_text = display.slot_value_text(field_id, slot.value) if slot is not None else "—"
    widgets.push_flash("success", f"已确认「{label}」：{value_text}")


def _cb_edit_confirm(field_id: str) -> None:
    state = st.session_state.get("ria_state")
    raw = st.session_state.get(f"edit_value_{field_id}")
    slot = state.slots.get(field_id) if state is not None else None
    label = slot.label if slot is not None else field_id
    try:
        new_value = display.parse_slot_edit_value(field_id, raw)
        state = flows.confirm_slot(state, field_id, new_value=new_value)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"编辑后确认失败：{exc}")
        return
    st.session_state["ria_state"] = state
    slot = state.slots.get(field_id)
    value_text = display.slot_value_text(field_id, slot.value) if slot is not None else "—"
    widgets.push_flash(
        "success",
        f"已编辑并确认「{label}」为 {value_text}（来源：用户编辑并确认）。",
    )


def _cb_reject(field_id: str) -> None:
    state = st.session_state.get("ria_state")
    slot = state.slots.get(field_id) if state is not None else None
    label = slot.label if slot is not None else field_id
    try:
        state = flows.reject_slot(state, field_id)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"拒绝失败：{exc}")
        return
    st.session_state["ria_state"] = state
    widgets.push_flash("info", f"已拒绝「{label}」：该槽位退回「缺失」，不会进入方案与测算。")


def _cb_generate_plan() -> None:
    state = st.session_state.get("ria_state")
    try:
        plan = flows.generate_plan_payload(state)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"生成方案失败：{exc}")
        return
    profile = plan["profile"]
    plan_id = st.session_state.get("ria_plan_id")
    if not plan_id:
        try:
            svc = flows.plan_service()
            plan_id = svc.create_plan(
                plan["plan_name"],
                category=getattr(profile, "category", "") or "",
                brand=getattr(profile, "brand", "") or "",
                notes="由「对话开户」生成（仅已确认信息）",
            )
        except Exception as exc:  # 方案库不可用 → 中文提示，不崩溃
            widgets.push_flash("error", f"创建方案失败：{exc}")
            return
    st.session_state["ria_plan_id"] = plan_id
    st.session_state["ria_plan_name"] = plan["plan_name"]
    st.session_state["ria_profile"] = profile
    st.session_state["ria_params"] = plan["params"]
    st.session_state["ria_assumptions"] = plan["assumptions"]
    st.session_state["ria_sites_confirmed"] = plan["sites"]
    st.session_state["ria_confirmations"] = plan["confirmations"]
    st.session_state["ria_pending_fields"] = plan["pending_fields"]
    st.session_state["ria_generated"] = True
    st.session_state["calc_defaults_confirmed"] = False
    # 让后续界面控件反映刚生成的参数与参考店
    widgets.init_param_widgets(plan["params"], overwrite=True)
    widgets.init_reference_widgets(profile)
    # 参数/画像变了，之前的测算结果作废
    for key in ("ria_revenue", "ria_calc", "ria_profile_rules", "ria_report", "ria_compare_result"):
        st.session_state[key] = None
    pending = plan["pending_fields"]
    widgets.push_flash(
        "success",
        f"已生成方案「{plan['plan_name']}」：仅使用已确认信息"
        f"（已确认 {len(plan['payload']['fields'])} 个槽位；待确认 {len(pending)} 项未纳入）。",
    )
    if pending:
        pending_labels = "、".join(
            (state.slots[fid].label or fid) if fid in state.slots else fid for fid in pending
        )
        widgets.push_flash(
            "warning",
            f"仍有待确认项未纳入方案与测算：{pending_labels}。如需纳入，请先在上方卡片确认。",
        )


# ---------------------------------------------------------------------------
# 渲染辅助
# ---------------------------------------------------------------------------


def _raw_edit_default(field_id: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, ReferenceStore):
        return format_value(field_id, value)
    if isinstance(value, (list, tuple)):
        return "、".join(str(v) for v in value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _slot_line(slot: Any) -> str:
    status = SLOT_STATUS_LABELS.get(slot.status, slot.status)
    return (
        f"- **{slot.label or slot.field_id}**：{display.slot_value_text(slot.field_id, slot.value)}"
        f" ｜ 状态：{status} ｜ 来源：{display.source_label(slot.source)}"
    )


# ---------------------------------------------------------------------------
# 视图
# ---------------------------------------------------------------------------


def render() -> None:
    st.header("对话开户")

    state = st.session_state.get("ria_state") or flows.create_conversation_state()
    st.session_state["ria_state"] = state
    last_turn = st.session_state.get("ria_last_turn")
    mode_text = flows.llm_mode_text(last_turn, state)
    st.markdown(f"**当前抽取模式：{mode_text}**")
    if mode_text == "规则抽取模式":
        st.caption(
            "当前 RIA_LLM_PROVIDER=none：仅使用规则抽取（离线，不访问网络）；配置 LLM 后将显示「LLM 增强模式」。"
        )
    else:
        st.caption("当前使用 LLM 适配器建议（仍为待确认，需逐项确认后才生效）。")
    if last_turn is not None and getattr(last_turn, "llm_note", ""):
        st.info(f"LLM 说明：{last_turn.llm_note}")

    # ---- 对话记录 ----
    st.subheader("对话记录")
    messages = st.session_state.get("ria_messages") or []
    if not messages:
        st.info(
            "请用一句自然语言描述开店需求，或点击「填入示例原句」。示例："
            + flows.DEMO_SENTENCE
        )
    else:
        for msg in messages:
            role = "user" if msg.get("role") == "user" else "assistant"
            with st.chat_message(role):
                st.markdown(msg.get("text") or "")

    # ---- 当前追问 ----
    nq = next_question(state)
    if nq:
        st.markdown(
            f"**下一个问题（{nq.get('label') or nq.get('field_id')}）**：{nq.get('question')}"
        )
        if nq.get("default") is not None:
            field_id = str(nq.get("field_id") or "")
            try:
                default_text = display.slot_value_text(field_id, nq.get("default"))
            except Exception:  # 防御：未知字段自定义值
                default_text = str(nq.get("default"))
            st.caption(f"默认建议：{default_text}（仅作建议，不会自动采用；点击「采用默认建议」或直接回复）")
    else:
        st.success("关键信息已齐全（所有关键槽位均已确认或用户填写），可点击「生成方案」进入后续测算。")

    widgets.text_input(
        "输入你的开店需求或回答",
        "dialogue_input",
        default="",
        placeholder="例如：" + flows.DEMO_SENTENCE,
    )
    cols = st.columns(4)
    with cols[0]:
        st.button("发送", key="dialogue_send", on_click=_cb_send, type="primary")
    with cols[1]:
        st.button("填入示例原句", key="dialogue_fill_demo", on_click=_cb_fill_demo)
    with cols[2]:
        st.button("采用默认建议", key="dialogue_suggest_defaults", on_click=_cb_suggest_defaults)
    with cols[3]:
        st.button("清空对话", key="dialogue_reset", on_click=_cb_reset)

    # ---- 待确认假设卡片 ----
    st.subheader("待确认假设卡片（AI 推断 / 默认建议）")
    pending = list(state.pending_confirmations())
    if not pending:
        st.caption("暂无待确认项（只有「已确认 / 用户已填写」的信息会进入方案、测算与报告）。")
    else:
        st.warning(
            f"以下 {len(pending)} 项为 AI 推断或默认建议，尚未确认："
            "未经确认不会进入方案、测算与报告。"
        )
        for field_id in pending:
            slot = state.slots.get(field_id)
            if slot is None:
                continue
            with st.container(border=True):
                st.markdown(f"**{slot.label or field_id}**（{field_id}）")
                st.markdown(f"- 当前值：{display.slot_value_text(field_id, slot.value)}")
                st.markdown(f"- 来源：{display.source_label(slot.source)}")
                st.markdown(f"- 月份：{display.source_month_text(slot.source)}")
                st.markdown(
                    f"- 状态：{SLOT_STATUS_LABELS.get(slot.status, slot.status)}"
                    f" ｜ 说明：{slot.note or '—'}"
                )
                edit_key = f"edit_value_{field_id}"
                if edit_key not in st.session_state:
                    st.session_state[edit_key] = _raw_edit_default(field_id, slot.value)
                st.text_input(
                    f"修改「{slot.label or field_id}」的值（编辑后确认用）", key=edit_key
                )
                bcols = st.columns(3)
                with bcols[0]:
                    st.button(
                        f"确认{slot.label or field_id}",
                        key=f"confirm_{field_id}",
                        on_click=_cb_confirm,
                        args=(field_id,),
                        type="primary",
                    )
                with bcols[1]:
                    st.button(
                        f"编辑后确认{slot.label or field_id}",
                        key=f"edit_confirm_{field_id}",
                        on_click=_cb_edit_confirm,
                        args=(field_id,),
                    )
                with bcols[2]:
                    st.button(
                        f"拒绝{slot.label or field_id}",
                        key=f"reject_{field_id}",
                        on_click=_cb_reject,
                        args=(field_id,),
                    )

    # ---- 槽位卡片 ----
    st.subheader("槽位卡片（已确认 / 待确认 / 缺失）")
    groups = display.slot_groups(state)
    st.markdown(
        f"**已确认 {len(groups['confirmed'])} 项 ｜ 待确认 {len(groups['pending'])} 项 ｜ "
        f"缺失 {len(groups['missing'])} 项**"
    )
    st.markdown("**✅ 已确认（可进入方案 / 测算 / 报告）**")
    if groups["confirmed"]:
        st.markdown("\n".join(_slot_line(slot) for slot in groups["confirmed"]))
    else:
        st.caption("暂无已确认项。")
    st.markdown("**⏳ 待确认（AI 推断 / 默认建议，不会进入计算与报告）**")
    if groups["pending"]:
        st.markdown("\n".join(_slot_line(slot) for slot in groups["pending"]))
    else:
        st.caption("暂无待确认项。")
    st.markdown("**⬜ 缺失（待补充）**")
    if groups["missing"]:
        st.markdown(
            "\n".join(
                f"- **{slot.label or slot.field_id}**：— ｜ 状态：缺失"
                for slot in groups["missing"]
            )
        )
    else:
        st.caption("无缺失项。")

    # ---- 生成方案 ----
    st.subheader("生成方案（确认门禁）")
    st.markdown(
        "「生成方案」只使用 `confirmed_payload()` 中**已确认 / 用户已填写**的信息；"
        "**待确认值不会进入计算与报告**。未确认/缺失的数值参数使用示例基线默认值，可在「测算与方案对比」继续编辑。"
    )
    st.button("生成方案", key="dialogue_generate_plan", on_click=_cb_generate_plan, type="primary")

    if st.session_state.get("ria_generated"):
        profile = st.session_state.get("ria_profile")
        plan_id = st.session_state.get("ria_plan_id") or "（尚未创建）"
        plan_name = st.session_state.get("ria_plan_name") or "未命名方案"
        st.markdown(f"**当前方案**：{plan_name} ｜ 方案编号：`{plan_id}`")
        rows = widgets.profile_summary_rows(profile)
        if rows:
            st.markdown(display.markdown_table(["字段", "已确认取值"], rows))
        pending_fields = st.session_state.get("ria_pending_fields") or []
        if pending_fields:
            labels = "、".join(
                (state.slots[fid].label or fid) if fid in state.slots else fid
                for fid in pending_fields
            )
            st.warning(f"未纳入本方案的待确认项（不会用于计算/报告）：{labels}")
        else:
            st.caption("无待确认项被排除；方案仅包含已确认信息。")

    st.button(
        "下一步：前往点位与位置数据",
        key="dialogue_goto_location",
        on_click=widgets.goto_view,
        args=(flows.VIEW_NAMES[1],),
    )


__all__ = ["render"]
