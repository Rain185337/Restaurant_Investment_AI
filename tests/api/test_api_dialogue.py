"""/api/v1/sessions/* 契约测试：证据链（抽取 → 槽位 → 确认门禁 → 生成方案）与错误路径。"""
from __future__ import annotations

from ria.agent.fields import KEY_FIELD_ORDER, SLOT_ORDER
from ria.ui import flows

DEMO = flows.DEMO_SENTENCE


def _create(client, **body):
    resp = client.post("/api/v1/sessions", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _send(client, session_id: str, text: str):
    resp = client.post(f"/api/v1/sessions/{session_id}/messages", json={"text": text})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _slot(snapshot: dict, field_id: str) -> dict:
    return next(item for item in snapshot["slots"] if item["field_id"] == field_id)


# ---------------------------------------------------------------------------
# 会话创建 / 读取
# ---------------------------------------------------------------------------


def test_create_session_returns_empty_snapshot(client):
    snapshot = _create(client)
    assert snapshot["session_id"].startswith("sess-")
    assert snapshot["llm_mode_text"] == "规则抽取模式"
    assert snapshot["llm_mode"] == "rule"
    assert snapshot["messages"] == []
    assert snapshot["pending_fields"] == []
    assert snapshot["can_generate"] is False
    assert snapshot["key_progress"] == {"confirmed": 0, "total": len(KEY_FIELD_ORDER)}
    assert snapshot["next_question"]["field_id"] == KEY_FIELD_ORDER[0]
    assert snapshot["next_question"]["question"]
    # 槽位按 SLOT_ORDER 有序，且字段齐全
    assert [item["field_id"] for item in snapshot["slots"]] == list(SLOT_ORDER)
    for item in snapshot["slots"]:
        assert item["status"] == "missing"
        assert item["display_value"] == "待补充"
        assert item["is_pending"] is False
        assert item["source_label"] == "未标注来源"


def test_create_session_accepts_empty_body(client):
    resp = client.post("/api/v1/sessions")
    assert resp.status_code == 200
    assert resp.json()["session_id"].startswith("sess-")


def test_create_session_with_profile_hint_marks_user_provided(client):
    snapshot = _create(client, profile_hint={"city": "成都", "budget": 250000})
    city = _slot(snapshot, "city")
    budget = _slot(snapshot, "budget")
    assert city["value"] == "成都"
    assert city["status"] == "user_provided"
    assert budget["value"] == 250000.0
    assert snapshot["key_progress"]["confirmed"] == 2
    assert snapshot["profile"]["city"] == "成都"


def test_create_session_with_invalid_profile_hint_returns_422(client):
    resp = client.post("/api/v1/sessions", json={"profile_hint": {"budget": -5}})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "总预算" in body["error"]["message"]


def test_get_session_roundtrip_and_unknown_404(client):
    snapshot = _create(client)
    resp = client.get(f"/api/v1/sessions/{snapshot['session_id']}")
    assert resp.status_code == 200
    assert resp.json() == snapshot

    missing = client.get("/api/v1/sessions/sess-not-exists")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert "会话" in missing.json()["error"]["message"]


# ---------------------------------------------------------------------------
# 消息抽取
# ---------------------------------------------------------------------------


def test_demo_message_extracts_slots_and_marks_inference_pending(client):
    session_id = _create(client)["session_id"]
    result = _send(client, session_id, DEMO)
    session = result["session"]
    turn = result["turn"]

    assert len(session["messages"]) == 2
    assert session["messages"][0]["role"] == "user"
    assert session["messages"][0]["text"] == DEMO
    assert session["messages"][1]["role"] == "assistant"
    assert session["messages"][1]["text"] == turn["reply"]

    assert _slot(session, "city")["value"] == "成都"
    assert _slot(session, "business_district")["value"] == "春熙路"
    assert _slot(session, "category")["value"] == "奶茶"
    assert _slot(session, "area_sqm")["value"] == 40.0
    assert _slot(session, "budget")["value"] == 300000.0
    assert _slot(session, "risk_preference")["value"] == "conservative"
    # 规则推断出的店型必须停在「AI 推断待确认」
    store_type = _slot(session, "store_type")
    assert store_type["status"] == "ai_inferred_unconfirmed"
    assert store_type["status_label"] == "AI 推断待确认"
    assert store_type["is_pending"] is True
    assert "规则推断" in store_type["source_label"]
    assert session["pending_fields"] == ["store_type"]
    assert session["can_generate"] is False

    assert turn["reply"]
    assert turn["inferred_fields"] == ["store_type"]
    assert "city" in turn["extracted_fields"]
    assert "store_type" in turn["updated_fields"]
    assert turn["pending_fields"] == ["store_type"]
    assert turn["next_question"]["field_id"] == "brand"
    assert turn["llm_note"] == ""
    assert session["last_turn_note"] == ""


def test_message_rejects_blank_text(client):
    session_id = _create(client)["session_id"]
    resp = client.post(f"/api/v1/sessions/{session_id}/messages", json={"text": "   "})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "请先输入内容" in resp.json()["error"]["message"]


def test_message_on_unknown_session_returns_404(client):
    resp = client.post("/api/v1/sessions/sess-missing/messages", json={"text": "在成都开店"})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# 确认门禁
# ---------------------------------------------------------------------------


def test_generate_plan_gate_excludes_unconfirmed_values(client):
    session_id = _create(client)["session_id"]
    _send(client, session_id, DEMO)

    resp = client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={})
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["pending_fields"] == ["store_type"]
    # 待确认的店型不进入方案画像 / 方案名 / 参数
    assert plan["profile"]["store_type"] is None
    assert plan["params"]["store_type"] == ""
    assert "社区店" not in plan["plan_name"]
    # 已确认/用户已填写的信息正常进入
    assert plan["profile"]["city"] == "成都"
    assert plan["profile"]["budget"] == 300000.0
    assert plan["params"]["budget"] == 300000.0
    assert plan["params"]["extras"]["defaults_used"] is True
    assert plan["params"]["daily_customers"] == 0.0
    assert plan["params"]["average_order_value"] == 0.0
    assert plan["plan_name"] == "成都春熙路奶茶开店方案"
    assert isinstance(plan["assumptions"], list)
    assert isinstance(plan["confirmations"], list)
    assert plan["sites"][0]["city"] == "成都"


def test_confirm_then_generate_plan_includes_value(client):
    session_id = _create(client)["session_id"]
    _send(client, session_id, DEMO)

    resp = client.post(f"/api/v1/sessions/{session_id}/slots/store_type/confirm", json={})
    assert resp.status_code == 200
    snapshot = resp.json()
    store_type = _slot(snapshot, "store_type")
    assert store_type["status"] == "confirmed"
    assert store_type["value"] == "community"
    assert snapshot["pending_fields"] == []
    assert snapshot["last_turn_note"] == ""

    plan = client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}).json()
    assert plan["pending_fields"] == []
    assert plan["profile"]["store_type"] == "community"
    assert plan["params"]["store_type"] == "community"
    assert plan["plan_name"] == "成都春熙路奶茶社区店开店方案"
    assert len(plan["confirmations"]) == 1
    assert plan["confirmations"][0]["field_id"] == "store_type"
    assert plan["confirmations"][0]["action"] == "confirm"


def test_generate_plan_after_all_key_fields_confirmed_sets_can_generate(client):
    session_id = _create(client, profile_hint={
        "budget": 300000,
        "city": "成都",
        "business_district": "春熙路",
        "category": "奶茶",
        "area_sqm": 40,
        "store_type": "community",
        "brand": "示例品牌",
        "experience": "first_time",
        "involvement": "full_time",
        "risk_preference": "conservative",
    })["session_id"]
    snapshot = client.get(f"/api/v1/sessions/{session_id}").json()
    assert snapshot["key_progress"]["confirmed"] == len(KEY_FIELD_ORDER)
    assert snapshot["can_generate"] is True
    assert snapshot["next_question"] is None

    plan = client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}).json()
    assert plan["pending_fields"] == []
    assert plan["profile"]["brand"] == "示例品牌"


def test_generate_plan_on_unknown_session_returns_404(client):
    resp = client.post("/api/v1/sessions/sess-missing/generate-plan", json={})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_quick_default_plan_payload(client):
    resp = client.post("/api/v1/sessions/quick-default", json={})
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["plan_name"] == "示例奶茶品牌·春熙路商场店开店方案"
    assert plan["profile"]["city"] == "成都"
    assert plan["profile"]["store_type"] == "mall"
    assert plan["params"]["daily_customers"] == 0.0
    assert plan["params"]["average_order_value"] == 0.0
    assert plan["params"]["extras"]["defaults_used"] is True
    assert plan["pending_fields"] == []


# ---------------------------------------------------------------------------
# 槽位确认 / 编辑后确认 / 拒绝
# ---------------------------------------------------------------------------


def test_edit_confirm_with_text_value(client):
    session_id = _create(client)["session_id"]
    _send(client, session_id, DEMO)

    resp = client.post(
        f"/api/v1/sessions/{session_id}/slots/store_type/confirm",
        json={"new_value": "商场店"},
    )
    assert resp.status_code == 200
    store_type = _slot(resp.json(), "store_type")
    assert store_type["value"] == "mall"
    assert store_type["display_value"] == "商场店"
    assert store_type["status"] == "confirmed"
    assert store_type["source"]["label"] == "用户编辑并确认"


def test_edit_confirm_parses_amount_text(client):
    session_id = _create(client)["session_id"]
    resp = client.post(
        f"/api/v1/sessions/{session_id}/slots/budget/confirm",
        json={"new_value": "35 万"},
    )
    assert resp.status_code == 200
    budget = _slot(resp.json(), "budget")
    assert budget["value"] == 350000.0
    assert budget["status"] == "confirmed"
    assert "35 万元" in budget["display_value"]


def test_edit_confirm_invalid_value_returns_422_chinese_error(client):
    session_id = _create(client)["session_id"]
    resp = client.post(
        f"/api/v1/sessions/{session_id}/slots/budget/confirm",
        json={"new_value": "abc"},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "总预算" in body["error"]["message"]
    # 失败后槽位保持缺失，未被写入脏值
    snapshot = client.get(f"/api/v1/sessions/{session_id}").json()
    assert _slot(snapshot, "budget")["status"] == "missing"
    assert _slot(snapshot, "budget")["value"] is None


def test_edit_confirm_blank_value_returns_422(client):
    session_id = _create(client)["session_id"]
    resp = client.post(
        f"/api/v1/sessions/{session_id}/slots/city/confirm",
        json={"new_value": ""},
    )
    assert resp.status_code == 422
    assert "不能为空" in resp.json()["error"]["message"]


def test_confirm_missing_slot_without_value_returns_422(client):
    session_id = _create(client)["session_id"]
    resp = client.post(f"/api/v1/sessions/{session_id}/slots/city/confirm", json={})
    assert resp.status_code == 422
    assert "尚无取值" in resp.json()["error"]["message"]


def test_confirm_unknown_slot_returns_422(client):
    session_id = _create(client)["session_id"]
    resp = client.post(f"/api/v1/sessions/{session_id}/slots/nope/confirm", json={})
    assert resp.status_code == 422
    assert "未知槽位" in resp.json()["error"]["message"]


def test_confirm_on_unknown_session_returns_404(client):
    resp = client.post("/api/v1/sessions/sess-missing/slots/city/confirm", json={})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_reject_slot_clears_value_and_returns_to_missing(client):
    session_id = _create(client)["session_id"]
    _send(client, session_id, DEMO)

    resp = client.post(f"/api/v1/sessions/{session_id}/slots/store_type/reject", json={})
    assert resp.status_code == 200
    snapshot = resp.json()
    store_type = _slot(snapshot, "store_type")
    assert store_type["value"] is None
    assert store_type["status"] == "missing"
    assert store_type["display_value"] == "待补充"
    assert snapshot["pending_fields"] == []

    plan = client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}).json()
    assert plan["pending_fields"] == []
    assert plan["profile"]["store_type"] is None
    assert any(item["action"] == "reject" for item in plan["confirmations"])


def test_reject_unknown_slot_returns_422(client):
    session_id = _create(client)["session_id"]
    resp = client.post(f"/api/v1/sessions/{session_id}/slots/nope/reject", json={})
    assert resp.status_code == 422
    assert "未知槽位" in resp.json()["error"]["message"]


# ---------------------------------------------------------------------------
# 默认建议 / 清空
# ---------------------------------------------------------------------------


def test_suggest_defaults_fills_missing_key_slots_as_unconfirmed(client):
    session_id = _create(client)["session_id"]
    resp = client.post(f"/api/v1/sessions/{session_id}/suggest-defaults", json={})
    assert resp.status_code == 200
    snapshot = resp.json()

    pending = snapshot["pending_fields"]
    assert pending
    assert "store_type" in pending
    assert "budget" in pending
    for field_id in pending:
        item = _slot(snapshot, field_id)
        assert item["status"] == "ai_inferred_unconfirmed"
        assert item["is_pending"] is True
        assert item["value"] is not None
        assert "默认建议" in item["source_label"]
    # 默认建议同样不越过确认门禁
    assert snapshot["can_generate"] is False
    plan = client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}).json()
    assert set(plan["pending_fields"]) == set(pending)
    assert plan["profile"]["store_type"] is None
    assert plan["params"]["budget"] is None
    assert snapshot["messages"][-1]["role"] == "assistant"


def test_reset_clears_messages_and_slots(client):
    session_id = _create(client)["session_id"]
    _send(client, session_id, DEMO)
    client.post(f"/api/v1/sessions/{session_id}/slots/store_type/confirm", json={})

    resp = client.post(f"/api/v1/sessions/{session_id}/reset", json={})
    assert resp.status_code == 200
    snapshot = resp.json()
    assert snapshot["session_id"] == session_id
    assert snapshot["messages"] == []
    assert snapshot["pending_fields"] == []
    assert snapshot["key_progress"]["confirmed"] == 0
    assert snapshot["can_generate"] is False
    assert snapshot["last_turn_note"] == ""
    assert all(item["status"] == "missing" for item in snapshot["slots"])


def test_reset_on_unknown_session_returns_404(client):
    resp = client.post("/api/v1/sessions/sess-missing/reset", json={})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"
