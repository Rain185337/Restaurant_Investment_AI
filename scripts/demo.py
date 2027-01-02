#!/usr/bin/env python
"""离线可复现的完整演示（纯命令行，不依赖 Streamlit，不访问网络）。

流程（与 docs/DEMO.md 一致）::

    对话抽取/确认门禁(T4) → 位置快照(T2 mock) → 营收区间(T3) → 画像规则(T6)
    → 测算(T1) → 风险(T6) → 方案保存/对比/回退/确认后应用(T5) → 中文报告(T6)

约定：
- 强制 ``LOCATION_PROVIDER=mock``、``RIA_LLM_PROVIDER=none``（全程离线，不调用真实 MCP/LLM）；
- 使用两套内置示例点位：``mock-mall-chunxi``（商场店）与 ``mock-community-jianshe``（社区店）；
- 示例数据全部带 mock 标注与「指数不是人数、非实时」口径提示；
- 方案库默认写入 ``data/demo_<时间戳>.db``（``data/`` 已被 .gitignore 忽略，不污染真实库 ``data/ria.db``）；
- 报告 Markdown 默认写入 ``data/demo_report_<时间戳>.md``（不写进 ``docs/``）。

用法::

    .venv/bin/python scripts/demo.py
    .venv/bin/python scripts/demo.py --db data/demo_my.db --report data/demo_my.md
    .venv/bin/python scripts/demo.py --month 202609 --no-report

退出码：成功 0；参数/数据错误为非 0（中文错误信息）。
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence

# 强制离线：在任何 ria.* 导入之前固定环境变量（覆盖外部设置，避免误连真实 MCP/LLM）
os.environ["LOCATION_PROVIDER"] = "mock"
os.environ["RIA_LLM_PROVIDER"] = "none"
os.environ.setdefault("RIA_DATA_MONTH", "202609")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ria.agent.dialogue import handle_message, new_state  # noqa: E402
from ria.calc import compute, run_monte_carlo, simulate_cashflow_timeline  # noqa: E402
from ria.contracts import (  # noqa: E402
    PlanVersion,
    RiaValidationError,
    ReferenceStore,
    UserProfile,
    snapshot_traffic_index,
)
from ria.location import get_provider  # noqa: E402
from ria.plans.service import PlanService  # noqa: E402
from ria.report import apply_profile_rules, build_report, evaluate_risks  # noqa: E402
from ria.report.reverse_stress import (  # noqa: E402
    evaluate_franchise_claim,
    franchise_claim_from_params,
)
from ria.report.risks import classify_risk_tiers  # noqa: E402
from ria.report.ranking import rank_candidates  # noqa: E402
from ria.calc.lifecycle import simulate_lifecycle_cashflow  # noqa: E402
from ria.revenue import channels as channels_mod  # noqa: E402
from ria.revenue import estimate, estimate_batch, field_audit as field_audit_mod  # noqa: E402
from ria.revenue.calibration_feedback import (  # noqa: E402
    actual_to_reference_store,
    attribute_profit_variance,
    compute_empirical_calibration,
)
from ria.scenarios import build_plan_draft  # noqa: E402

# ---------------------------------------------------------------------------
# 演示台词（T4 已覆盖的演示原句 / 变体；「不想冒太大风险」「我自己看店」「第一次开店」
# 等表达均在 tests/unit/test_agent_*.py 中覆盖）
# ---------------------------------------------------------------------------

MALL_USER_LINE = (
    "我想在成都春熙路开一家 60㎡ 的商场奶茶店，预算 50 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)
# T4 演示原句（成都/40㎡/奶茶加盟店/30 万/第一次开店/我自己看店/不想冒太大风险）的社区店变体：
# 仅把商圈换成 T2 社区示例点所在的「建设路」，其余措辞与原句一致。
COMMUNITY_USER_LINE = (
    "我想在成都建设路开一家 40㎡ 的奶茶加盟店，预算 30 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)
BRAND_LINE = "还没想好品牌"
CONFIRM_LINE = "确认"

# 示例参考店（与 mock 夹具同尺度）：日客流 150 人、客单价 18 元，
# 参考店客流指数 = 该站点日均客流指数（snapshot_traffic_index 口径），相对热度 = 1.0。
REFERENCE_STORE_DAILY_CUSTOMERS = 150.0
REFERENCE_STORE_AOV = 18.0

SEP = "=" * 78
SUB = "-" * 78


def _money(value: Optional[float]) -> str:
    return "—" if value is None else f"¥{value:,.0f}"


def _money2(value: Optional[float]) -> str:
    return "—" if value is None else f"¥{value:,.2f}"


def _num(value: Optional[float], digits: int = 1, unit: str = "") -> str:
    return "不可回本/—" if value is None else f"{value:,.{digits}f}{unit}"


def _range(rv: Any, *, digits: int = 0) -> str:
    if rv is None:
        return "—"
    fmt = f"{{:,.{digits}f}}"
    return f"{fmt.format(rv.low)} / {fmt.format(rv.base)} / {fmt.format(rv.high)}"


def _price_range(rv: Any) -> str:
    if rv is None:
        return "—"
    return f"¥{rv.low:,.2f} / ¥{rv.base:,.2f} / ¥{rv.high:,.2f}"


def _heading(title: str) -> None:
    print(f"\n{SEP}\n{title}\n{SEP}")


def _step(step: str, title: str) -> None:
    print(f"\n{SUB}\n【{step}】{title}\n{SUB}")


# ---------------------------------------------------------------------------
# 1) 对话抽取与确认门禁（T4）
# ---------------------------------------------------------------------------


def run_dialogue(lines: Sequence[str], label: str) -> dict[str, Any]:
    """跑一轮多轮对话，返回 state 与 confirmed_payload。"""
    print(f"· 场景：{label}")
    state = new_state()
    for line in lines:
        turn = handle_message(state, line)
        reply = (turn.reply or "").replace("\n", " ")
        next_q = turn.next_question
        print(f"  用户> {line}")
        print(f"  助手> {reply[:110]}{'…' if len(reply) > 110 else ''}")
        print(
            "       待确认："
            + (", ".join(turn.pending_confirmations) if turn.pending_confirmations else "无")
            + " ｜ 下一问："
            + (f"{next_q.get('label')}（{next_q.get('field_id')}）" if next_q else "无（关键信息齐全）")
        )
    payload = state.confirmed_payload()
    confirmed = {
        fid: slot.status
        for fid, slot in state.slots.items()
        if slot.value is not None and slot.status in ("user_provided", "confirmed")
    }
    print("  已确认槽位：" + "、".join(f"{fid}({status})" for fid, status in confirmed.items()))
    print(
        "  确认门禁：confirmed_payload 只含 user_provided/confirmed 字段；"
        f"待确认项 {len(state.pending_confirmations())} 个"
    )
    return {"state": state, "payload": payload, "profile": payload["profile"]}


# ---------------------------------------------------------------------------
# 2) 位置快照（T2 mock）
# ---------------------------------------------------------------------------


def pick_site(store_type: str) -> tuple[Any, Any]:
    provider = get_provider("mock")
    query = "成都商场" if store_type == "mall" else "成都社区"
    for site in provider.resolve_sites(query, city="成都"):
        if site.type == store_type:
            return provider, site
    raise RuntimeError(f"mock 位置层未找到店型为 {store_type!r} 的示例候选点")


def print_snapshot(snapshot: Any) -> None:
    site = snapshot.site
    print(
        f"  点位：{site.id} ｜ {site.name} ｜ 类型 {site.type} ｜ 统计月份 {snapshot.month} ｜ "
        f"{'示例数据（mock）' if snapshot.is_mock else '实时 MCP'}"
    )
    print(
        "  日型客流指数（相对指数，非人数）：工作日 "
        f"{snapshot.daily_traffic.get('workday', 0):,.0f} ｜ 周末 "
        f"{snapshot.daily_traffic.get('weekend', 0):,.0f} ｜ 节假日 "
        f"{snapshot.daily_traffic.get('holiday', 0):,.0f}"
    )
    comp = snapshot.competition or {}
    print(
        f"  竞争供给：同类点位 {comp.get('count')} 个 ｜ 密度 "
        f"{_num(comp.get('density_per_km2'), 2, ' 个/km²')} ｜ 半径 {comp.get('radius_m')} m"
        "（点位数量可能含商场分区，不等于独立门店数）"
    )
    walk = (snapshot.reach or {}).get("walk") or {}
    walk_text = "、".join(f"{k} 分钟 {v} km²" for k, v in walk.items()) or "—"
    print(f"  步行可达圈面积：{walk_text}")
    if snapshot.warnings:
        print(f"  mock 徽标/口径提示：{snapshot.warnings[0]}")
    print(f"  来源条目：{len(snapshot.sources)} 条（每条带 tool / month / is_mock）")


# ---------------------------------------------------------------------------
# 3) 完整案例装配：对话 → 位置 → 营收 → 画像规则 → 测算 → 风险
# ---------------------------------------------------------------------------


def build_case(
    store_type: str,
    dialogue: dict[str, Any],
    *,
    use_reference: bool,
    month: str,
    claim: Optional[dict[str, Any]] = None,
    channel: Optional[dict[str, Any]] = None,
    seasonality: Optional[dict[str, Any]] = None,
    field_audit: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """把对话确认结果接到场景模板、位置快照、营收模型、画像规则、测算与风险。

    ``claim``（可选）：品牌方招商宣称口径（P0-4 招商话术核验），只进入风险与报告对照，不影响测算数字。
    ``channel`` / ``seasonality`` / ``field_audit``（可选，P1）：双渠道、淡旺季季节系数与实地踩点回填；
    未提供时与 P0 口径逐位一致。
    """
    label = {"mall": "商场店 · 春熙路（示例）", "community": "社区店 · 建设路（示例）"}[store_type]
    profile = dialogue["profile"]

    # 场景模板（config/scenarios.yaml）提供面积/租金/人工/装修等可编辑默认参考值（模型假设）
    draft = build_plan_draft(store_type, profile)
    params = replace(draft.params)
    overrides = {
        key: value
        for key, value in dialogue["payload"]["cost_params"].items()
        if key in params.to_dict() and value is not None
    }
    params = replace(params, **overrides)
    # R3 口径：模板默认的成本参数是「示例默认值」，不是用户逐项核对的实际报价；
    # 界面测算页有「成本参数来源核对」勾选框（勾选后 defaults_used=False），此处保持未核对状态。
    extras: dict[str, Any] = {**dict(params.extras or {}), "defaults_used": True}
    if claim:
        extras["franchise_claim"] = dict(claim)
    if channel:
        extras["channel_model"] = dict(channel)
    if seasonality:
        extras["seasonality"] = dict(seasonality)
    if field_audit:
        extras["field_audit"] = dict(field_audit)
    params = replace(params, extras=extras)

    provider, site = pick_site(store_type)
    snapshot = provider.fetch_snapshot(site, month)

    if use_reference:
        # 参考店指数必须与候选点同口径、同尺度：取该站点日均客流指数（snapshot_traffic_index）
        ref_index = snapshot_traffic_index(snapshot)
        profile = replace(
            profile,
            reference_store=ReferenceStore(
                daily_customers=REFERENCE_STORE_DAILY_CUSTOMERS,
                traffic_index=ref_index,
                average_order_value=REFERENCE_STORE_AOV,
                store_name="示例参考店（同品牌门店）",
                city="成都",
                month=month,
                note=(
                    "示例参考店：日客流 150 人、客单价 18 元；参考店客流指数 = 该站点日均客流指数"
                    f"（{ref_index:,.2f}，与 mock 夹具同尺度），仅用于演示校准口径"
                ),
            ),
        )

    est = estimate(snapshot, profile, params=params)
    # P1-1：双渠道开启时把 estimate 解析出的渠道参数（含骑行可达修正）同步给计算引擎
    channel_info = est.extra.get("channels") if isinstance(est.extra, dict) else None
    if isinstance(channel_info, dict) and channel_info.get("enabled"):
        synced_extras = dict(params.extras or {})
        cm = dict(synced_extras.get("channel_model") or {})
        cm.update(channels_mod.channel_calc_payload(channel_info))
        cm["enabled"] = True
        synced_extras["channel_model"] = cm
        params = replace(params, extras=synced_extras)
    outcome = apply_profile_rules(profile, params)
    # T1 D3（已修复）：模板 params 的 daily_customers / average_order_value 默认为 0（不冒充用户锚点），
    # 提供有效 revenue_inputs 时 compute 允许 params.average_order_value == 0，无需再回填 est 中值。
    calc = compute(outcome.params, profile=profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(
        profile,
        calc,
        revenue=est,
        snapshot=snapshot,
        params=outcome.params,
        unconfirmed_fields=dialogue["state"].pending_confirmations(),
    )
    return {
        "label": label,
        "store_type": store_type,
        "dialogue": dialogue,
        "profile": profile,
        "site": site,
        "snapshot": snapshot,
        "params": params,
        "est": est,
        "outcome": outcome,
        "calc": calc,
        "risks": risks,
        "draft": draft,
        "use_reference": use_reference,
    }


def print_estimate(case: dict[str, Any]) -> None:
    est = case["est"]
    print(f"  —— 位置 → 经营假设（校准方式：{est.calibration}）——")
    print(
        f"  相对热度 {est.relative_heat.base:.3f} ｜ 竞争修正 {est.competition_adjustment.base:.3f}"
        f" ｜ 可达修正 {est.reach_adjustment.base:.3f}"
    )
    print(f"  校准说明：{est.calibration_note}")
    print(f"  日客流区间（人/日）：{_range(est.daily_customers)}")
    print(f"  客单价区间（元/人）：{_price_range(est.average_order_value)}")
    print(f"  月营收区间（元/月）：{_range(est.monthly_revenue)}")
    print(
        f"  假设 {len(est.assumptions)} 条 ｜ 来源 {len(est.sources)} 条 ｜ 警告 {len(est.warnings)} 条"
    )
    extra = est.extra if isinstance(est.extra, dict) else {}
    af = extra.get("audience_fit") if isinstance(extra.get("audience_fit"), dict) else {}
    ts = extra.get("time_slot_fit") if isinstance(extra.get("time_slot_fit"), dict) else {}
    pf = extra.get("price_tier_fit") if isinstance(extra.get("price_tier_fit"), dict) else {}
    ca = extra.get("competition_analysis") if isinstance(extra.get("competition_analysis"), dict) else {}
    print("  —— P0 位置特征诊断（模型假设/诊断，非实时、指数不是人数）——")
    print(
        f"  密度口径：{extra.get('site_index_density')}（{extra.get('density_basis')}；统计面积 {extra.get('scope_area_km2')} km²）"
        f" ｜ 消费画像：{extra.get('consumption_profile_key')}（tilt {extra.get('consumption_tilt')}）"
    )
    if af:
        print(
            f"  客群-品类匹配：{af.get('status')} 得分 {af.get('score')} ｜ 温和系数 {af.get('factor')} ｜ "
            + ("已计入日客流" if af.get("applied") else "仅诊断提示（默认不乘入日客流）")
        )
    if ts:
        print(
            f"  时段-业态对齐：{ts.get('status')} ｜ 对齐率 {ts.get('alignment_ratio')} ｜ "
            f"覆盖率 {ts.get('coverage')} ｜ 等级 {ts.get('mismatch_level')}（采样不足时按 insufficient_hours 不误报）"
        )
    if pf:
        print(
            f"  餐饮价格带：期望消费 {pf.get('expected_dining_spend')} 元 ｜ 客单价锚点 {pf.get('anchor_aov')} 元 ｜ "
            f"80% 累积上限 {pf.get('p80_upper_bound')} 元 ｜ 错配={pf.get('mismatch')}"
        )
    if ca:
        print(
            f"  竞争供需：demand_support={ca.get('demand_support')} ｜ 有效竞争负荷 {ca.get('effective_load')} ｜ "
            f"集聚阶段 {ca.get('agglomeration_stage')}（{ca.get('agglomeration_label')}）"
        )
    cap = extra.get("capacity") if isinstance(extra.get("capacity"), dict) else {}
    if cap.get("available"):
        print(
            f"  —— P1 产能上限诊断：Q_max={cap.get('max_daily_orders')} 单/日"
            f"（限制因素 {cap.get('limiting_factor')}）｜ 中位利用率 {float(cap.get('utilization_ratio') or 0):.0%}"
            f" ｜ 超载状态 {cap.get('exceeded')} ｜ 封顶={'是' if cap.get('capped') else '否'} ——"
        )
    ch = extra.get("channels") if isinstance(extra.get("channels"), dict) else {}
    if ch.get("enabled"):
        print(
            f"  —— P1 双渠道：外卖占比 {float(ch.get('delivery_share') or 0):.0%}"
            f" ｜ 骑行可达面积 {ch.get('bike_area_km2')} km²（修正 ×{float(ch.get('bike_reach_factor') or 1):.3f}）"
            f" ｜ 外卖客单价系数 ×{float(ch.get('delivery_aov_multiplier') or 1):.2f}"
            f" ｜ 日单量 堂食 {ch.get('dine_in_daily_orders'):.1f} / 外卖 {ch.get('delivery_daily_orders'):.1f} ——"
        )
    fe = extra.get("field_audit") if isinstance(extra.get("field_audit"), dict) else {}
    if fe.get("provided"):
        prop = fe.get("property") if isinstance(fe.get("property"), dict) else {}
        dr = fe.get("daily_range") if isinstance(fe.get("daily_range"), dict) else None
        print(
            f"  —— P1 实地踩点：模式 {fe.get('mode')} ｜ 物业红线={'触发' if prop.get('blocked') else '未触发'}"
            f" ｜ 微观曝光系数 {fe.get('exposure_factor')}"
            f" ｜ 实地日客流区间 {dr.get('low') if dr else None}/{dr.get('base') if dr else None}/{dr.get('high') if dr else None} 人/日 ——"
        )
    for warning in est.warnings[:2]:
        print(f"    ⚠ {warning}")


def print_peer_batch(mall: dict[str, Any], community: dict[str, Any]) -> None:
    """P0-1：多点位同口径相对校准（estimate_batch → peer_relative，半校准）。"""
    print("  —— 多点位横向对比（estimate_batch，P0-1）——")
    try:
        ests = estimate_batch(
            [mall["snapshot"], community["snapshot"]],
            community["profile"],
            community["params"],
        )
    except Exception as exc:  # 诊断输出失败不阻断演示
        print(f"    （多点位对比生成失败，已跳过：{exc}）")
        return
    for label, est in zip((mall["label"], community["label"]), ests):
        print(
            f"    · {label}：校准 {est.calibration} ｜ 相对热度中位 {est.relative_heat.base:.3f}"
            f"（区间 {est.relative_heat.low:.3f}~{est.relative_heat.high:.3f}）｜ 日客流中位 "
            f"{est.daily_customers.base:,.1f} 人/日 ｜ 月营收中位 {est.monthly_revenue.base:,.0f} 元/月"
        )
    print(
        "    · 说明：peer_relative 为半校准（未绑定真实参考店），围栏面积密度归一后按几何均值锚点 × 0.45 弹性；"
        "适用于点位横向对比排序，单点绝对客流仍需参考店或实地计数核实。"
    )


def print_decision_support(case: dict[str, Any]) -> None:
    """P0-4：三层决策门禁 + 逆向底线 + 招商话术核验（演示输出）。"""
    risks = case["risks"]
    gate = classify_risk_tiers(risks)
    print("  —— 三层决策门禁（P0-4）——")
    print(
        f"    门禁状态：{gate.get('gate_label')}（红线拦截 {gate['counts']['hard_kill']} / "
        f"可谈判优化 {gate['counts']['negotiable']} / 前置核实 {gate['counts']['verify_required']}）"
    )
    print(f"    说明：{gate.get('gate_text')}")
    try:
        from ria.report.reverse_stress import evaluate_reverse_stress

        rs = evaluate_reverse_stress(
            case["calc"], case["outcome"].params, profile=case["profile"], revenue=case["est"]
        )
    except Exception as exc:
        print(f"    （逆向底线求解失败，已跳过：{exc}）")
        return
    rent = rs.get("rent") or {}
    cust = rs.get("customers") or {}
    runway = rs.get("cash_runway") or {}
    print("  —— 逆向底线与安全边际（P0-4）——")
    print(f"    目标回本（按风险偏好）：{rs.get('target_payback_months'):.0f} 个月")
    if rs.get("max_affordable_rent") is not None:
        print(
            f"    最高可承受月租金（含押金联动）：{rs['max_affordable_rent']:,.2f} 元/月 ｜ 需降租 "
            f"{rs.get('rent_gap', 0):,.2f} 元/月（约 {float(rs.get('rent_cut_pct') or 0):.0%}）"
        )
    else:
        print(f"    最高可承受月租金：None（{rent.get('note')}）")
    print(
        f"    目标回本所需最低日客流：{rs.get('required_daily_customers')} 人/日 ｜ "
        f"客流安全边际：{rs.get('safety_margin_pct')} ｜ 保本日客流 {cust.get('break_even_daily_customers')} 人/日"
    )
    print(
        f"    营收压力情景（{runway.get('stress_revenue_ratio', 0.6):.0%} 营收）月净现金流："
        f"{rs.get('stress_monthly_net_cashflow'):,.2f} 元/月 ｜ 流动资金存活月数：{rs.get('working_capital_runway_months')}"
        f" ｜ 含预算缓冲：{rs.get('budget_buffer_runway_months')}"
    )
    claim_raw = franchise_claim_from_params(case["outcome"].params)
    if claim_raw:
        claim = evaluate_franchise_claim(claim_raw, case["calc"], case["est"], case["outcome"].params)
        print("  —— 招商口径核验（照妖镜，P0-4）——")
        print(
            f"    宣称月营收 {claim.get('claimed_monthly_revenue')} 元 ｜ 相对模型（中位/高档）"
            f"{claim.get('ratio_vs_base')} / {claim.get('ratio_vs_high')} 倍 ｜ 隐含坪效 {claim.get('implied_sales_per_sqm')} 元/㎡·月"
        )
        print(
            f"    结论：{'明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）' if claim.get('over_optimistic') else '未明显偏离模型区间（仍需核实）'}"
            f" ｜ 尽调：{claim.get('due_diligence')}"
        )


def print_rules_and_calc(case: dict[str, Any]) -> None:
    outcome, calc = case["outcome"], case["calc"]
    print(f"  —— 画像规则（{len(outcome.rules)} 条，确定性、带理由）——")
    for rule in outcome.rules:
        print(f"    - {rule.rule}：{rule.field} {rule.before} → {rule.after}（{rule.reason[:46]}）")
    params_extras = dict(getattr(outcome.params, "extras", None) or {})
    defaults_used = bool(params_extras.get("defaults_used"))
    print(
        "  —— 成本参数来源："
        + (
            "示例默认值（defaults_used=True，需按实际核实；界面勾选核对后转用户确认）——"
            if defaults_used
            else "已核对 / 用户输入——"
        )
    )
    print("  —— 测算结果（稳态月口径；新增成本项/爬坡/折旧默认关闭）——")
    print(
        f"  初始投入：{_money(calc.total_initial_investment)} ｜ 月营收：{_money2(calc.monthly_revenue)}"
        f" ｜ 月总成本：{_money2(calc.monthly_total_cost)} ｜ 月净利：{_money2(calc.monthly_net_profit)}"
        f"（净利率 {calc.profit_margin:.1%}）"
    )
    print(f"  月营收区间（低/中/高，元/月）：{_range(calc.monthly_revenue_range)}")
    print(f"  月净利区间（低/中/高，元/月）：{_range(calc.monthly_net_profit_range)}")
    print(
        f"  静态回本：{_num(calc.payback_months, 2, ' 个月')} ｜ "
        f"累计净现金流回正：{_num(calc.cumulative_payback_month, 2, ' 个月')}"
    )
    print(f"  回本口径：{calc.payback_note}")
    print(
        f"  保本日客流：{_num(calc.break_even_daily_customers, 1, ' 人/日')}"
        f"（取整 {calc.break_even_daily_customers_rounded}）｜ "
        f"月保本营收：{_money2(calc.break_even_monthly_revenue)} ｜ "
        f"固定月成本：{_money2(calc.fixed_monthly_costs)}"
    )
    roi_month = "—" if calc.monthly_roi is None else f"{calc.monthly_roi * 100:.2f}%"
    roi_year = "—" if calc.annual_roi is None else f"{calc.annual_roi * 100:.2f}%"
    print(
        f"  ROI：月 {roi_month} ｜ 年化 {roi_year} ｜ 预算：{_money(calc.budget)}"
        f"（{calc.budget_status}，超支 {_money(calc.budget_exceeded)}）"
    )
    print("  三情景：")
    for key in ("optimistic", "neutral", "pessimistic"):
        item = calc.scenarios.get(key)
        if item is None:
            continue
        print(
            f"    - {item.label}（{key}）：日客流 {item.daily_customers:.1f} ｜ "
            f"月净利 {_money2(item.monthly_net_profit)} ｜ 回本 {_num(item.payback_months, 2, ' 个月')}"
        )
    if calc.tornado:
        print("  龙卷风（按摆幅降序，前 3）：")
        for item in calc.tornado[:3]:
            print(
                f"    - {item.factor_label}：摆幅 {_num(item.swing, 2)}"
                f"（目标 {item.target_metric}，{item.low_value:.4g} → {item.high_value:.4g}）"
            )
    print(f"  测算 warnings：{len(calc.warnings)} 条 ｜ 来源：{len(calc.sources)} 条")
    for warning in calc.warnings[:2]:
        print(f"    ⚠ {warning}")
    print(f"  —— 风险清单（{len(case['risks'])} 条，按严重级排序）——")
    for risk in case["risks"]:
        print(f"    - [{risk.severity}] {risk.code}：{risk.title}")
    if case["risks"]:
        top = case["risks"][0]
        print(f"  最高风险证据：{top.evidence[:90]}")
        print(f"  核实建议：{top.suggestion[:90]}")


def print_p1_features(case: dict[str, Any]) -> None:
    """P1：双渠道成本联动 / 淡旺季现金流时间轴 / 蒙特卡洛概率压力测试。"""
    est, calc = case["est"], case["calc"]
    params = case["outcome"].params
    profile = case["profile"]
    extra = est.extra if isinstance(est.extra, dict) else {}
    ch = extra.get("channels") if isinstance(extra.get("channels"), dict) else {}
    print("  —— P1-1 双渠道成本联动（平台佣金仅外卖营收 / 包材按外卖单量）——")
    if ch.get("enabled"):
        comm_item = calc.monthly_item("platform_commission")
        pkg_item = calc.monthly_item("monthly_packaging")
        print(
            f"    外卖月营收 {_money2(ch.get('monthly_delivery_revenue'))}（占 {float(ch.get('delivery_revenue_share') or 0):.0%}）"
            f" ｜ 外卖月单量 {float(ch.get('monthly_delivery_orders') or 0):,.0f} 单"
        )
        print(
            f"    平台佣金 {_money2(comm_item.amount if comm_item else 0)} 元 = 外卖月营收 × {float(ch.get('delivery_commission_rate') or 0):.0%}"
            f"（不乘堂食营收）｜ 包材 {_money2(pkg_item.amount if pkg_item else 0)} 元 = 固定包材 + 外卖单量 × {float(ch.get('packaging_cost_per_order') or 0):.2f} 元/单"
        )
        print(f"    月营收（含双渠道）{_money2(calc.monthly_revenue)} ｜ 月净利 {_money2(calc.monthly_net_profit)}")
    else:
        print("    （本案例未开启 channel_model；默认关闭时与 P0 口径逐位一致）")
    season = params.extras.get("seasonality") if isinstance(getattr(params, "extras", None), dict) else None
    if isinstance(season, dict):
        try:
            tl = simulate_cashflow_timeline(
                case["calc"],
                params,
                category_key=est.extra.get("category_key"),
                working_capital=float(getattr(params, "working_capital", 0.0) or 0.0),
            )
            pb = tl.get("seasonal_payback_month")
            print("  —— P1-1 淡旺季 + 爬坡期逐月现金流时间轴 ——")
            print(
                f"    开业月份 {tl['opening_month']} 月 ｜ 季节系数来源 {tl['seasonality_source']}"
                f" ｜ 含淡旺季累计回本 {_num(pb, 2, ' 个月')} ｜ 谷底第 {tl.get('trough_month')} 个经营月（{tl.get('trough_calendar_month')} 月）"
            )
            print(
                f"    最大累计经营现金缺口 {_money2(tl.get('peak_operating_deficit'))} 元 ｜ 流动资金 {_money2(tl.get('working_capital'))} 元"
                f" ｜ 是否击穿={'是（SEASONAL_CASH_CRUNCH）' if tl.get('working_capital_breached') else '否'}"
            )
        except Exception as exc:  # 诊断输出失败不阻断演示
            print(f"    （淡旺季现金流模拟失败，已跳过：{exc}）")
    else:
        print("  —— P1-1 淡旺季现金流：本案例未启用 seasonality ——")
    try:
        mc = run_monte_carlo(
            case["calc"], est, params, profile, category_key=est.extra.get("category_key")
        )
        print(f"  —— P1-2 概率压力测试（蒙特卡洛 {mc['n_trials']:,} 次，seed={mc['seed']}，纯标准库确定性）——")
        print(
            f"    稳态月净利 P10/P50/P90 = {_money2(mc['profit_p10'])} / {_money2(mc['profit_p50'])} / {_money2(mc['profit_p90'])}"
            f" ｜ 稳态月亏损概率 {float(mc['monthly_loss_prob']):.1%}"
        )
        print(
            f"    首年累计经营利润 P10/P50/P90 = {_money2(mc['first_year_profit_p10'])} / {_money2(mc['first_year_profit_p50'])} / {_money2(mc['first_year_profit_p90'])}"
            f" ｜ 首年亏损概率 {float(mc['first_year_loss_prob']):.1%}"
        )
        print(
            f"    回本周期 P50/P90 = {mc['payback_p50']} / {mc['payback_p90']} 个月"
            f" ｜ 不可回本概率 {float(mc['unrecoverable_prob']):.1%}"
            f" ｜ {float(mc['threshold_months']):.0f} 个月内回本概率 {float(mc['payback_within_threshold_prob']):.1%}"
            f" ｜ 首年流动资金击穿概率 {float(mc['cash_crunch_prob']):.1%}"
        )
        print("    · 口径：模拟概率基于所设输入分布假设，不是真实发生概率，不构成投资建议。")
        mc_risks = evaluate_risks(
            profile,
            case["calc"],
            revenue=est,
            snapshot=case["snapshot"],
            params=params,
            monte_carlo=mc,
        )
        risk_codes = {r.code for r in mc_risks}
        mono = [c for c in ("HIGH_LOSS_PROBABILITY", "CASH_CRUNCH_PROB_HIGH") if c in risk_codes]
        print(f"    蒙特卡洛风险：{'、'.join(mono) if mono else '无（概率低于警戒线）'}")
    except Exception as exc:
        print(f"    （蒙特卡洛模拟失败，已跳过：{exc}）")


def print_field_audit_compare(online: dict[str, Any], audited: dict[str, Any]) -> None:
    """P1-3：线上初筛 vs 实地踩点校准（版本对比示例）。"""
    print("  —— P1-3 实地踩点回填闭环：线上初筛 vs 实地踩点校准（field_audit）——")
    for label, case in (("线上初筛（未校准）", online), ("实地踩点校准（field_audit）", audited)):
        est = case["est"]
        print(
            f"    · {label}：校准={est.calibration} ｜ 日客流中位 {est.daily_customers.base:,.1f} 人/日"
            f"（{est.daily_customers.low:,.1f}~{est.daily_customers.high:,.1f}）｜ 月营收中位 {_money(est.monthly_revenue.base)} 元/月"
            f" ｜ 月净利 {_money2(case['calc'].monthly_net_profit)}"
        )
    fe = audited["est"].extra.get("field_audit") if isinstance(audited["est"].extra, dict) else {}
    if isinstance(fe, dict) and fe.get("provided"):
        dm = fe.get("daily_meta") if isinstance(fe.get("daily_meta"), dict) else {}
        print(
            f"    踩点参数：模式 {fe.get('mode')} ｜ 日均有效过路客流 {dm.get('effective_footfall')} 人/日"
            f" ｜ 微观曝光系数 {fe.get('exposure_factor')} ｜ 物业红线={'触发（PROPERTY_COMPLIANCE_BLOCK）' if (fe.get('property') or {}).get('blocked') else '未触发'}"
        )
        print(
            "    公式：Q_field = 日均有效过路客流 ×（昭示捕捉率 × 微观曝光系数）× 进店转化率；"
            "实地校准不再乘竞争/可达修正，也不再触发 LOCATION_UNCALIBRATED。"
        )
    online_codes = {r.code for r in online["risks"]}
    audited_codes = {r.code for r in audited["risks"]}
    print(
        "    风险码对比：线上初筛 LOCATION_UNCALIBRATED="
        f"{'有' if 'LOCATION_UNCALIBRATED' in online_codes else '无'}"
        f" → 实地校准 LOCATION_UNCALIBRATED={'有' if 'LOCATION_UNCALIBRATED' in audited_codes else '无'}"
        f" ｜ 实地来源 kind=user={'是' if audited['est'].daily_customers.source and audited['est'].daily_customers.source.kind == 'user' else '否'}"
    )
    hard_block_sample = field_audit_mod.evaluate_property_checks(
        {"fire_safety": False}, category_key="milk_tea"
    )
    print(
        "    物业红线示例（消防不可整改）："
        f"blocked={hard_block_sample.get('blocked')} → PROPERTY_COMPLIANCE_BLOCK(high) → 三层门禁 🔴 红线拦截"
    )


# ---------------------------------------------------------------------------
# 4) 方案库：保存 / 对比 / 回退 / 确认后应用（T5）
# ---------------------------------------------------------------------------


def print_site_ranking(mall: dict[str, Any], community_ref: dict[str, Any], community_p1: dict[str, Any]) -> None:
    """P2-1 多候选点位批量评估与帕累托决策矩阵演示（示例）。"""
    from ria.report.reverse_stress import evaluate_reverse_stress

    print("  —— 多候选点位批量评估（门禁优先排序 + 四维加权 + 帕累托前沿）——")
    candidates: list[dict[str, Any]] = []
    for cid, case, label in (
        ("mall-chunxi", mall, "商场店·春熙路（未校准）"),
        ("community-ref", community_ref, "社区店·建设路（参考店校准）"),
        ("community-p1", community_p1, "社区店·建设路（参考店+双渠道+淡旺季）"),
    ):
        profile = case["profile"]
        calc = case["calc"]
        est = case["est"]
        try:
            mc = run_monte_carlo(calc, est, case["params"], profile=profile, category_key=est.extra.get("category_key"))
        except Exception:
            mc = None
        reverse = evaluate_reverse_stress(calc, case["params"], profile=profile, revenue=est)
        risks = evaluate_risks(
            profile,
            calc,
            revenue=est,
            snapshot=case["snapshot"],
            params=case["params"],
            monte_carlo=mc,
        )
        gate = classify_risk_tiers(risks)
        candidates.append(
            {
                "candidate_id": cid,
                "label": label,
                "profile": profile,
                "params": case["params"],
                "revenue": est,
                "calc": calc,
                "risks": risks,
                "gate": gate,
                "reverse_stress": reverse,
                "monte_carlo": mc,
            }
        )
    ranked = rank_candidates(candidates, community_ref["profile"])
    for cand in ranked["ranking"]:
        dims = cand.get("dimensions") or {}
        print(
            f"  #{cand['rank']} {cand['label']} ｜ {cand['gate_label']} ｜ 综合分 {cand['score']:.1f}"
            f"（回本 {dims.get('payback_speed', 0):.0f} / 下行 {dims.get('downside_safety', 0):.0f} / "
            f"位置 {dims.get('location_fit', 0):.0f} / 资金 {dims.get('capital_efficiency', 0):.0f}）"
            f" ｜ 首年亏损概率 {float(cand.get('first_year_loss_prob') or 0):.1%}"
            f" ｜ 帕累托前沿 {'是' if cand.get('is_pareto_optimal') else '否'}"
        )
    print(f"  帕累托有效前沿：{ranked.get('pareto_frontier')}")
    priority = ranked.get("field_audit_priority") or []
    print(
        "  实地踩点优先级："
        + " → ".join(
            f"{p.get('label')}（{p.get('calibration')}{'，需实地核实' if p.get('needs_field_audit') else ''}）"
            for p in priority[:3]
        )
    )
    for entry in ranked.get("negotiation_points") or []:
        if entry.get("talking_points"):
            print(f"  谈判筹码·{entry.get('label')}：" + "；".join(entry["talking_points"][:2]))
            break
    print(f"  备注：{ranked.get('note')}")


def print_lifecycle(case: dict[str, Any]) -> None:
    """P2-2 租约与加盟合同生命周期演示（3 年租约递增/免租/抽成/续约/翻新 + NPV/IRR）。"""
    print("  —— 租约与加盟合同生命周期（36 个月、装修 2 月/免租 1 月、年递增 6%、抽成 8%、续约费/翻新）——")
    lease = {
        "enabled": True,
        "lease_term_months": 36,
        "pre_open_decoration_months": 2,
        "rent_free_months": 1,
        "annual_escalation_rate": 0.06,
        "percentage_rent_rate": 0.08,
        "property_fee_per_month": 0.0,
        "annual_renewal_fee": 2000.0,
        "mandatory_renovation_cycle_months": 24,
        "renovation_cost": 15000.0,
        "deposit_refundable_at_end": True,
    }
    franchise = {
        "enabled": True,
        "authorization_months": 36,
        "protection_radius_m": 500.0,
        "supply_chain_markup_pp": 0.02,
        "mandatory_renovation_cycle_months": 0,
        "renovation_cost": 0.0,
        "annual_renewal_fee": 0.0,
        "deposit_non_refundable": False,
        "franchise_deposit": 0.0,
    }
    params = replace(case["params"])
    params.extras = {
        **dict(params.extras or {}),
        "lease_contract": lease,
        "franchise_contract": franchise,
    }
    est = case["est"]
    category_key = est.extra.get("category_key") if isinstance(est.extra, dict) else None
    life = simulate_lifecycle_cashflow(
        case["calc"], params, category_key=category_key, discount_rate_annual=0.08
    )
    risks = evaluate_risks(
        case["profile"],
        case["calc"],
        revenue=est,
        snapshot=case["snapshot"],
        params=params,
        lifecycle=life,
    )
    pb = life.get("lifecycle_payback_month")
    ratio = life.get("lease_coverage_ratio")
    irr = life.get("irr_annual")
    print(
        f"  开业前空烧 {_money2(life.get('pre_open_cash_burn'))}（装修 2 月 - 免租 1 月 = 1 月租金）"
        f" ｜ 生命周期真实回本 {pb:.2f} 个月" if pb is not None else f"  开业前空烧 {_money2(life.get('pre_open_cash_burn'))} ｜ 租期内不可回本"
    )
    print(
        f"  租期覆盖比 {ratio:.2f}（<1 表示租期内未回本）｜ 回本后剩余盈利窗口 {float(life.get('post_payback_profit_months') or 0):.2f} 个月"
    )
    print(
        f"  NPV {_money(life.get('npv'))} ｜ 年化 IRR {(f'{irr:.1%}' if irr is not None else '—')}"
        f" ｜ 峰值总资金需求 {_money(life.get('peak_total_cash_need'))}"
    )
    print(
        f"  租期累计净收益（不含/含退押金）{_money(life.get('lease_term_net_profit'))} / "
        f"{_money(life.get('lease_term_net_profit_with_deposit'))}"
    )
    contract_codes = [
        f"{r.code}({r.severity})"
        for r in risks
        if r.code in (
            "LEASE_SHORTER_THAN_PAYBACK",
            "RENT_ESCALATION_SQUEEZE",
            "PRE_OPEN_CASH_BURN_HIGH",
            "FRANCHISE_CONTRACT_TRAP",
        )
    ]
    print(f"  合同风险码：{contract_codes or '未触发'}")


def print_actuals_feedback(case: dict[str, Any]) -> None:
    """P2-3 投后实绩回流 → 四维偏差归因 → 经验贝叶斯建议 → 真实参考店反哺新点位。"""
    print("  —— 投后实绩回流：模拟开业后 3 个月实绩 → 四维归因 → 贝叶斯建议 → 转 ReferenceStore ——")
    est = case["est"]
    calc = case["calc"]
    prof = case["profile"]
    days = float((calc.params_snapshot or {}).get("operating_days_per_month") or 30.0)
    q0 = float(est.daily_customers.base)
    aov0 = float(est.average_order_value.base)
    fixed0 = float(calc.fixed_monthly_costs or 0.0)
    variable_rate = (
        max(0.0, (calc.monthly_total_cost - fixed0) / calc.monthly_revenue)
        if calc.monthly_revenue
        else 0.0
    )
    actuals: list[dict[str, Any]] = []
    for idx, (month_key, q_factor, aov_factor) in enumerate(
        (("202610", 0.86, 1.01), ("202611", 0.93, 1.00), ("202612", 0.98, 1.02))
    ):
        q1 = round(q0 * q_factor, 2)
        aov1 = round(aov0 * aov_factor, 2)
        revenue1 = round(q1 * aov1 * days, 2)
        fixed1 = round(fixed0 * 1.04, 2)
        cost1 = round(fixed1 + revenue1 * variable_rate, 2)
        actuals.append(
            {
                "month": month_key,
                "operating_days": days,
                "actual_daily_customers": q1,
                "actual_aov": aov1,
                "actual_monthly_revenue": revenue1,
                "actual_fixed_cost": fixed1,
                "actual_monthly_total_cost": cost1,
                "actual_monthly_net_profit": round(revenue1 - cost1, 2),
                "notes": f"演示示例：模拟开业第 {idx + 1} 个月实绩（非真实经营数据）",
            }
        )
    latest = attribute_profit_variance(calc, est, actuals[-1])
    empirical = compute_empirical_calibration(
        [
            {
                "month": row["month"],
                "predicted_monthly_revenue": est.monthly_revenue.base,
                "actual_monthly_revenue": row["actual_monthly_revenue"],
            }
            for row in actuals
        ],
        category_key=(est.extra.get("category_key") if isinstance(est.extra, dict) else "generic") or "generic",
    )
    version = PlanVersion(
        version_id="demo-open-store",
        plan_id="demo-plan",
        version_no=1,
        label="模拟已开业门店",
        status="confirmed",
        profile=prof,
        site=case["site"],
        snapshot=case["snapshot"],
        params=case["params"],
        revenue=est,
        calc=calc,
    )
    ref = actual_to_reference_store(version, actuals)
    new_profile = replace(prof, reference_store=ref)
    new_est = estimate(case["snapshot"], new_profile, params=case["params"], reference_store=ref)
    print(
        f"  最新月（{actuals[-1]['month']}）预测净利 {_money(latest['predicted_profit'])} vs 实绩 "
        f"{_money(latest['actual_profit'])}，偏差 {latest['profit_error']:+,.0f} 元（{latest['bias_direction']}）"
    )
    print(
        f"  四维归因：客流 {latest['delta_customers']:+,.0f} ｜ 客单 {latest['delta_aov']:+,.0f} ｜ "
        f"变动成本率 {latest['delta_variable_cost_rate']:+,.0f} ｜ 固定成本 {latest['delta_fixed_cost']:+,.0f} ｜ "
        f"结构 {latest['delta_revenue_structure']:+,.0f} ｜ 闭合 {latest['delta_consistency']:+,.0f} ｜ 残差 {latest['identity_residual']:.6f}"
    )
    print(f"  归因诊断：{latest['diagnosis']}")
    print(
        f"  经验贝叶斯建议系数 {empirical['suggested_factor']:.4f}（n={empirical['n']}，默认未生效："
        f"applied={empirical['applied']}，需用户显式确认）"
    )
    print(
        f"  实绩转真实参考店：{ref.store_name} ｜ 日客流 {ref.daily_customers:.1f} 人/日 ｜ "
        f"客单价 {ref.average_order_value:.2f} 元 ｜ 指数 {ref.traffic_index:,.2f}"
    )
    print(
        f"  反哺新点位校准：{new_est.calibration} ｜ 日客流区间 {_range(new_est.daily_customers)} ｜ "
        f"来源 kind={(ref.source.kind if ref.source else '—')}"
    )


def _save(svc: PlanService, plan_id: str, case: dict[str, Any], label: str) -> Any:
    return svc.save_version(
        plan_id,
        label=label,
        profile=case["profile"],
        site=case["site"],
        candidate_sites=[case["site"]],
        snapshot=case["snapshot"],
        params=case["outcome"].params,
        assumptions=list(case["est"].assumptions) + list(case["draft"].assumptions),
        revenue=case["est"],
        calc=case["calc"],
        confirmations=list(case["dialogue"]["payload"]["confirmations"]),
        notes="离线演示（mock 示例数据，非真实经营预测）",
        extra=_version_extra(case),
    )


def _version_extra(case: dict[str, Any]) -> dict[str, Any]:
    extra: dict[str, Any] = {"demo": True, "store_type": case["store_type"], "is_mock": True}
    extras = getattr(case["outcome"].params, "extras", None)
    if isinstance(extras, dict) and "defaults_used" in extras:
        extra["defaults_used"] = bool(extras.get("defaults_used"))
    return extra


def run_plans(
    mall: dict[str, Any], community: dict[str, Any], community_ref: dict[str, Any], db_path: Path
) -> tuple[Any, Any]:
    """保存版本 → 对比 → 回退 → 确认/应用。返回 (已应用版本, 对比结果)。"""
    svc = PlanService(db_path)
    plan_mall = svc.create_plan("方案A · 商场店（春熙路示例）", category="奶茶", brand="待定")
    plan_com = svc.create_plan("方案B · 社区店（建设路示例）", category="奶茶", brand="待定")

    v_mall = _save(svc, plan_mall, mall, "商场店 · 未校准（默认）")
    v_com1 = _save(svc, plan_com, community, "社区店 · 未校准（默认）")
    v_com2 = _save(svc, plan_com, community_ref, "社区店 · 参考店校准（同尺度示例）")
    print(f"  方案库：{db_path}")
    print(f"  已保存：方案A v{v_mall.version_no}（{v_mall.status}，{v_mall.version_id}）")
    print(f"          方案B v{v_com1.version_no}（{v_com1.status}，{v_com1.version_id}）")
    print(f"          方案B v{v_com2.version_no}（{v_com2.status}，{v_com2.version_id}）")

    print("\n  —— 确认门禁：未确认版本不可应用 ——")
    try:
        svc.apply_version(v_com1.version_id)
        print("  ✗ 未确认版本被应用（不应发生）")
    except RiaValidationError as exc:
        print(f"  已按规则拒绝：{exc}")

    v_conf = svc.confirm_version(v_mall.version_id)
    print(f"  确认方案A v{v_conf.version_no}：状态 {v_conf.status}")

    print("\n  —— 对比（基准：方案A 商场店未校准）——")
    cmp = svc.compare([v_mall.version_id, v_com1.version_id, v_com2.version_id])
    for col in cmp.columns:
        print(f"  列：{col.label}{'（基准）' if col.is_baseline else ''}")
    for row in cmp.rows:
        values = []
        for val in row.values:
            if hasattr(val, "base"):  # RangeValue
                values.append(f"{val.low:,.0f}/{val.base:,.0f}/{val.high:,.0f}")
            elif isinstance(val, list):
                values.append(f"[{len(val)} 条风险]")
            elif val is None:
                values.append("—")
            elif isinstance(val, (int, float)):
                values.append(f"{val:,.1f}")
            else:
                values.append(str(val))
        print(f"  {row.label}：{' ｜ '.join(values)}")
    for line in cmp.highlights[1:]:
        print(f"  · {line}")
    if cmp.warnings:
        print(f"  对比警告（末条为固定免责）：{cmp.warnings[-1]}")

    print("\n  —— 回退（复制成新版本，不改写历史）→ 确认 → 应用 ——")
    v_rb = svc.rollback(
        plan_com, v_com2.version_id, reason="回退到参考店校准版本（演示）", confirmed=True
    )
    print(
        f"  回退生成：v{v_rb.version_no}（{v_rb.version_id}）｜ parent={v_rb.parent_version_id} ｜ "
        f"标签 {v_rb.label} ｜ 状态 {v_rb.status}"
    )
    v_apply = svc.apply_version(v_rb.version_id)
    print(f"  确认后应用：状态 {v_apply.status} ｜ applied_at={v_apply.applied_at}")
    audits = svc.list_confirmations(v_rb.version_id)
    print("  确认审计：" + "；".join(f"{c.action}（{c.note[:26]}）" for c in audits))
    print(
        "  历史保留：方案B 现有版本 "
        f"{[f'v{v.version_no}:{v.status}' for v in svc.list_versions(plan_com)]}"
    )
    return v_apply, cmp


# ---------------------------------------------------------------------------
# 5) 报告（T6）
# ---------------------------------------------------------------------------


def run_report(
    version: Any, case: dict[str, Any], cmp: Any, report_path: Optional[Path]
) -> Any:
    report = build_report(version, case["calc"], case["est"], comparisons=cmp)
    print(f"  标题：{report.title}")
    print(f"  副标题：{report.subtitle}")
    print(f"  章节（{len(report.sections)}）：{' / '.join(s.title for s in report.sections)}")
    print(
        f"  风险 {len(report.risks)} 条（high {sum(1 for r in report.risks if r.severity == 'high')}）｜ "
        f"来源 {len(report.sources)} 条 ｜ 假设 {len(report.assumptions)} 条 ｜ "
        f"画像规则 {len(report.applied_rules)} 条"
    )
    for item in report.verification_checklist[:3]:
        print(f"  最值得先核实：{item[:100]}")
    print(f"  免责声明：{report.disclaimer[:80]}…")
    print(
        f"  口径检查：mock 徽标 {'有' if '示例数据' in report.markdown else '无'} ｜ "
        f"指数不是人数 {'有' if '不是人数' in report.markdown else '无'} ｜ "
        f"不构成投资建议 {'有' if '不构成投资建议' in report.markdown else '无'}"
    )
    risk_codes = {r.code for r in report.risks}
    print(
        f"  成本参数来源声明：meta.defaults_used={report.meta.get('defaults_used')} ｜ "
        f"COST_DEFAULTS_USED 风险 {'有' if 'COST_DEFAULTS_USED' in risk_codes else '无'} ｜ "
        f"附录「参数来源声明」{'有' if '参数来源声明' in report.markdown else '无'}"
    )
    gate = report.meta.get("decision_gate") or {}
    rs = report.meta.get("reverse_stress") or {}
    claim = report.meta.get("franchise_claim") or {}
    print(
        f"  P0 决策门禁：{gate.get('gate_label')}（红线 {gate.get('counts', {}).get('hard_kill', 0)} / "
        f"可谈判 {gate.get('counts', {}).get('negotiable', 0)} / 前置核实 {gate.get('counts', {}).get('verify_required', 0)}）"
        f" ｜ 三层门禁段 {'有' if '决策门禁（三层）' in report.markdown else '无'}"
    )
    print(
        f"  逆向底线：目标回本 {rs.get('target_payback_months')} 个月 ｜ 最高可承受月租金 {rs.get('max_affordable_rent')} 元/月 ｜ "
        f"目标客流 {rs.get('required_daily_customers')} 人/日 ｜ 逆向底线段 {'有' if '逆向底线与安全边际' in report.markdown else '无'}"
    )
    if claim.get("provided"):
        print(
            f"  招商口径核验：{'明显偏乐观（CLAIM_OVER_OPTIMISTIC）' if claim.get('over_optimistic') else '未明显偏离'} ｜ "
            f"偏离（中位/高档）{claim.get('ratio_vs_base')}/{claim.get('ratio_vs_high')} 倍 ｜ 招商核验段 "
            f"{'有' if '招商口径核验' in report.markdown else '无'}"
        )
    mc = report.meta.get("monte_carlo") or {}
    tl = report.meta.get("cashflow_timeline") or {}
    ch = report.meta.get("channel_summary") or {}
    fa_meta = report.meta.get("field_audit") or {}
    print(
        f"  P1 概率压力测试：{mc.get('n_trials')} 次模拟（seed={mc.get('seed')}）｜ 首年亏损概率 "
        f"{float(mc.get('first_year_loss_prob') or 0):.1%} ｜ 首年现金击穿概率 {float(mc.get('cash_crunch_prob') or 0):.1%}"
        f" ｜ 报告概率表 {'有' if '概率压力测试（蒙特卡洛' in report.markdown else '无'}"
    )
    print(
        f"  P1 报告透出：双渠道 {'启用' if ch.get('enabled') else '未启用'} ｜ "
        f"淡旺季 {'启用' if tl else '未启用'} ｜ 实地踩点 {'已回填' if fa_meta.get('provided') else '未回填'}"
        f" ｜ 新风险码 {[c for c in report.meta.get('risk_codes', []) if c in ('CAPACITY_EXCEEDED', 'SEASONAL_CASH_CRUNCH', 'PROPERTY_COMPLIANCE_BLOCK', 'HIGH_LOSS_PROBABILITY', 'CASH_CRUNCH_PROB_HIGH')]}"
    )
    p2_life = report.meta.get("lifecycle_cashflow") or {}
    p2_rank = report.meta.get("site_ranking") or {}
    p2_actual = report.meta.get("actuals_review") or {}
    print(
        f"  P2 报告透出：合同生命周期 {'启用' if p2_life.get('enabled') else '未启用'} ｜ "
        f"多点位排序 {'有' if p2_rank.get('ranking') else '无'} ｜ "
        f"投后实绩复盘 {'有' if p2_actual.get('latest') else '无'}"
        f" ｜ 新风险码 {[c for c in report.meta.get('risk_codes', []) if c in ('LEASE_SHORTER_THAN_PAYBACK', 'RENT_ESCALATION_SQUEEZE', 'PRE_OPEN_CASH_BURN_HIGH', 'FRANCHISE_CONTRACT_TRAP')]}"
    )
    print(f"  Markdown 长度：{len(report.markdown)} 字符")
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report.markdown, encoding="utf-8")
        print(f"  已写出 Markdown：{report_path}")
    return report


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="餐饮开店选址与投资测算 Agent — 离线演示（mock）")
    parser.add_argument("--db", default=None, help="演示用 SQLite 路径（缺省 data/demo_<时间戳>.db）")
    parser.add_argument(
        "--report", default=None, help="报告 Markdown 输出路径（缺省 data/demo_report_<时间戳>.md）"
    )
    parser.add_argument("--no-report", action="store_true", help="不写出报告 Markdown 文件")
    parser.add_argument(
        "--month", default=None, help="统计月份 YYYYMM（缺省 RIA_DATA_MONTH 或 202609）"
    )
    args = parser.parse_args(argv)

    month = args.month or os.environ.get("RIA_DATA_MONTH") or "202609"
    os.environ["RIA_DATA_MONTH"] = month  # mock 快照缺省月份跟随

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    db_path = Path(args.db) if args.db else REPO_ROOT / "data" / f"demo_{stamp}.db"
    if args.no_report:
        report_path: Optional[Path] = None
    else:
        report_path = (
            Path(args.report) if args.report else REPO_ROOT / "data" / f"demo_report_{stamp}.md"
        )

    _heading("餐饮开店选址与投资测算 Agent · 离线演示（mock 示例数据，不构成投资建议）")
    print("模式：LOCATION_PROVIDER=mock ｜ RIA_LLM_PROVIDER=none（规则抽取）｜ 统计月份 " + month)
    print("说明：示例点位 / 指数 / 成本均为 mock 或模型假设，非真实 MCP 数据、非实时、指数不是人数。")

    # 案例 1：商场店（未校准，默认路径）
    _step("1/12", "对话：槽位抽取 + 确认门禁（商场店 · 春熙路示例）")
    mall_dialogue = run_dialogue([MALL_USER_LINE, BRAND_LINE], "商场店 · 春熙路（示例）")
    _step("2/12", "位置快照（T2 mock）→ 营收区间（T3，未校准）→ 规则/测算/风险（T6/T1）")
    mall = build_case("mall", mall_dialogue, use_reference=False, month=month)
    print_snapshot(mall["snapshot"])
    print_estimate(mall)
    print_rules_and_calc(mall)

    # 案例 2：社区店（AI 推断店型待确认 → 用户确认）
    _step("3/12", "对话：AI 推断店型待确认 → 用户确认（社区店 · 建设路示例）")
    community_dialogue = run_dialogue(
        [COMMUNITY_USER_LINE, BRAND_LINE, CONFIRM_LINE], "社区店 · 建设路（示例）"
    )
    _step("4/12", "位置快照（T2 mock）→ 营收区间（T3，未校准）→ 规则/测算/风险（T6/T1）")
    community = build_case("community", community_dialogue, use_reference=False, month=month)
    print_snapshot(community["snapshot"])
    print_estimate(community)
    print_rules_and_calc(community)
    print_peer_batch(mall, community)
    print_decision_support(community)

    # 案例 3：社区店 + 参考店校准（同尺度示例参考店）+ 招商宣称核验示例
    _step("5/12", "参考店校准示例（示例参考店：日客流 150 人，参考店指数 = 该站点日均指数）")
    community_ref = build_case(
        "community",
        community_dialogue,
        use_reference=True,
        month=month,
        claim={
            "monthly_revenue": 150000.0,
            "payback_months": 8.0,
            "source_note": "演示示例：品牌方招商会宣称口径（非真实招商材料）",
        },
    )

    ref = community_ref["profile"].reference_store
    print(
        f"  示例参考店：日客流 {ref.daily_customers:.0f} 人 ｜ 客单价 {ref.average_order_value:.0f} 元 ｜ "
        f"参考店客流指数 {ref.traffic_index:,.2f}（= 该站点日均指数，与 mock 夹具同尺度）"
    )
    print_estimate(community_ref)
    print_rules_and_calc(community_ref)
    print_decision_support(community_ref)

    # P1-1/P1-2：双渠道 + 淡旺季 + 蒙特卡洛（社区店 · 参考店校准 + P1 示例）
    _step("6/12", "P1 决策升级：双渠道成本联动 + 淡旺季现金流 + 蒙特卡洛概率压力测试（示例）")
    community_p1 = build_case(
        "community",
        community_dialogue,
        use_reference=True,
        month=month,
        channel={
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.10,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        },
        seasonality={"enabled": True, "opening_month": 11},
    )
    print("  案例：社区店 · 参考店校准 + 双渠道（外卖 40%/佣金 20%/包材 1.5 元/单）+ 淡旺季（11 月开业）")
    print_p1_features(community_p1)

    # P1-3：实地踩点回填闭环（线上初筛 vs 实地踩点校准）
    _step("7/12", "P1-3 实地踩点回填闭环：线上初筛（未校准）vs 实地踩点校准（field_audit）")
    community_field = build_case(
        "community",
        community_dialogue,
        use_reference=False,
        month=month,
        field_audit={
            "property_checks": {
                "fire_safety": True,
                "exhaust_and_env": True,
                "power_capacity": True,
                "water_drainage": True,
                "rider_access": True,
            },
            "micro_exposure": {
                "visibility_cone": 4,
                "main_flow_side": 4,
                "storefront_width_access": 4,
                "sun_shade_side": 3,
            },
            "daily_effective_footfall": 4200.0,
            "mode": "footfall_funnel",
        },
    )
    print_estimate(community_field)
    print_field_audit_compare(community, community_field)

    # P2-1：多候选点位批量筛选与帕累托前沿
    _step("8/12", "P2-1 多候选点位批量评估：门禁优先排序 + 风险偏好加权分 + 帕累托前沿")
    print_site_ranking(mall, community_ref, community_p1)

    # P2-2：租约与加盟合同生命周期
    _step("9/12", "P2-2 租约与加盟合同生命周期：免租/递增/抽成取高/续约/翻新 + NPV/IRR + 合同风险码")
    print_lifecycle(community_ref)

    # P2-3：投后实绩回流 → 四维归因 → 贝叶斯校准 → 参考店反哺
    _step("10/12", "P2-3 投后实绩回流：四维利润偏差归因 + 经验贝叶斯自校准 + 实绩转真实参考店")
    print_actuals_feedback(community_ref)

    # 方案库 / 对比 / 回退 / 应用
    _step("11/12", "方案保存 / 对比 / 回退 / 确认后应用（T5 SQLite 方案库，不污染真实库）")
    v_apply, cmp = run_plans(mall, community, community_ref, db_path=db_path)

    # 报告
    _step("12/12", "生成中文报告（T6；Markdown 写到 data/，不写进 docs/）")
    run_report(v_apply, community_ref, cmp, report_path)

    _step("总结", "演示完成")
    print("  · mock 示例数据：位置快照来自 ria/location/fixtures/*.json，非真实 MCP 返回、非实时。")
    print("  · 指数不是人数：日型/小时客流指数仅用于相对热度与校准，日客流为估算区间。")
    print("  · 默认未校准：相对热度 = 1.0 并给出警告；参考店校准需与候选点同口径同尺度。")
    print("  · P0-1 多点位横向对比：estimate_batch → peer_relative（按围栏面积密度归一，夹紧半校准）。")
    print("  · P0-2 位置特征诊断：餐饮价格区间桶 / 客群-品类匹配 / 时段对齐（采样不足不误报）。")
    print("  · P0-3 供需分母竞争：高客流核心商圈的竞争惩罚更轻（有效竞争负荷），并检测同品牌蚕食。")
    print("  · P0-4 三层决策门禁 + 逆向底线（最高可承受月租金/目标客流/现金存活月数）+ 招商口径核验。")
    print("  · P1-1 双渠道（堂食+外卖）：平台佣金仅对外卖营收计提、包材按外卖单量计；产能上限诊断（CAPACITY_EXCEEDED，默认不封顶）；淡旺季+爬坡现金流（SEASONAL_CASH_CRUNCH）。")
    print("  · P1-2 蒙特卡洛概率压力测试（纯标准库、固定种子 2,000 次）：P10/P50/P90、首年亏损概率（HIGH_LOSS_PROBABILITY）与现金击穿概率（CASH_CRUNCH_PROB_HIGH）。")
    print("  · P1-3 实地踩点回填：物业硬伤一票否决（PROPERTY_COMPLIANCE_BLOCK → 红线）、微观曝光评分、过路漏斗/竞品小票校准（field_audit 优先级仅低于参考店）。")
    print("  · P2-1 多候选点位批量筛选：门禁优先字典序（红线点位永不排在无红线点位前）+ 风险偏好四维加权分 + 三维帕累托前沿。")
    print("  · P2-2 租约与加盟合同生命周期（默认关闭）：免租期/年递增/保底抽成取高/续约费/翻新/押金退还 → 租期覆盖比 + NPV/IRR + 4 类合同风险码（风险库 30 类）。")
    print("  · P2-3 投后实绩回流：四维利润偏差归因闭合 + 经验贝叶斯收缩（默认需用户确认）+ 实绩转真实参考店（reference_store 最高优先级）。")
    print("  · 画像规则只调整建议参数（爬坡/管理成本/悲观情景），不改变确定性财务公式。")
    print("  · 成本参数初始为示例默认值（defaults_used=True → COST_DEFAULTS_USED 风险与参数来源声明）；")
    print("    在界面「测算与方案对比」勾选「成本参数来源核对」后转用户确认（defaults_used=False）。")
    print("  · 本演示不访问网络、不调用真实 MCP / LLM；输出不构成投资建议。")
    print(f"  · 演示库：{db_path}")
    if report_path is not None:
        print(f"  · 报告：{report_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - 手工演示脚本入口
    sys.exit(main())
