"""T6 结论建议：条件式/概率式表述、最坏现金需求、核实清单与免责声明。

写作约束（同时也是测试断言）：
- 只做条件式 / 概率式表述（「在当前假设下……」「若……则……」）；
- 禁止绝对化措辞（保证 / 稳赚 / 一定赚钱 / 肯定赚 / 包赚 / 必然 / 绝对 等）；
- 不替用户拍板；末尾固定「不构成投资建议」与模型局限说明；
- 外部传入的文本（如上游 warnings）先经 ``soften_absolute_wording`` 软化后再进入报告。
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional

from ria.contracts import CalcResult, RevenueEstimate, RiskItem, SiteSnapshot, UserProfile
from ria.report.config import config_value, load_profile_rules_config, payback_threshold_months
from ria.report.formatting import fmoney, fmonths, fnum, fpeople, fpct

__all__ = [
    "DISCLAIMER",
    "FORBIDDEN_ABSOLUTE_WORDS",
    "build_executive_summary",
    "conditional_statements",
    "soften_absolute_wording",
    "top_verifications",
    "worst_case_cash_need",
]

#: 报告中禁止出现的绝对化措辞
FORBIDDEN_ABSOLUTE_WORDS: tuple[str, ...] = (
    "保证",
    "稳赚",
    "一定赚钱",
    "肯定赚",
    "包赚",
    "必然",
    "绝对",
)

#: 上下文相关的软化替换（先做，避免「不是承诺值」这类别扭表达）：
#: 否定句（「…不是保证值」）→ 中性的「…不构成承诺」，语义仍为「估算 / 不作承诺」
_CONTEXT_SOFTEN: tuple[tuple[str, str], ...] = (
    ("不是保证值", "不构成承诺"),
    ("不是保证收益", "不构成承诺的收益"),
    ("不是保证", "不构成承诺"),
    ("无法保证", "无法承诺"),
    ("不能保证", "不能承诺"),
    ("不保证", "不承诺"),
)

#: 通用词面软化（兜底；`保证(?!金)` 保护「加盟保证金」等行业术语不被改写）
_WORDING_SOFTEN = {
    "保证": "承诺",
    "稳赚": "稳健获利",
    "一定赚钱": "更可能获利",
    "肯定赚": "更可能获利",
    "包赚": "可能获利",
    "必然": "通常",
    "绝对": "完全",
}

_WORDING_SOFTEN_RE = re.compile("保证(?!金)|稳赚|一定赚钱|肯定赚|包赚|必然|绝对")

#: 固定免责声明（含模型局限）
DISCLAIMER = (
    "本报告基于你输入的参数、公开资料与（可能为示例的）位置数据，按确定性规则与模板生成，"
    "仅作为决策参考，不构成投资建议，也不代替你作出投资决策。\n"
    "模型局限：位置数据中的客流指数为相对指数（不是人数、非实时），数据为月级汇总；"
    "营收与净利为区间估算；静态回本未考虑资金时间价值；"
    "测算未预见政策变化、租金上涨、竞争加剧、开业延期与装修超支等因素。"
    "实际经营结果可能与测算存在较大差异，请在签约前完成核实清单。"
)

_RISK_LABELS = {"conservative": "保守", "balanced": "均衡", "aggressive": "进取"}


def soften_absolute_wording(text: Any) -> str:
    """把外部文本中的绝对化措辞替换为中性措辞（避免报告出现禁用词）。

    - 先做上下文替换：「不是保证值」→「不构成承诺」（不产生「不是承诺值」这种别扭说法）；
    - 再做词面 softening（「保证」→「承诺」等）；
    - 「加盟保证金」等行业术语（保证 + 金）不做改写，不改变口径含义。
    """
    out = str(text or "")
    for bad, good in _CONTEXT_SOFTEN:
        out = out.replace(bad, good)
    return _WORDING_SOFTEN_RE.sub(lambda m: _WORDING_SOFTEN[m.group(0)], out)


def worst_case_cash_need(
    calc: CalcResult, config: Optional[Mapping[str, Any]] = None
) -> tuple[float, str]:
    """最坏现金需求估算：初始投入 + 悲观情景月亏损 × 现金缺口月数（配置化）。

    返回 ``(金额, 口径说明)``；任何风险偏好下都要展示。
    """
    cfg = config if config is not None else load_profile_rules_config()
    months = float(config_value(cfg, "advice", "pessimistic_cash_gap_months"))
    total = float(calc.total_initial_investment or 0.0)
    pessimistic = calc.get_scenario("pessimistic")
    if pessimistic is not None and pessimistic.monthly_net_profit < 0:
        gap = -float(pessimistic.monthly_net_profit)
        need = total + gap * months
        detail = (
            f"初始投入 {fmoney(total)} + 悲观情景月亏损 {fmoney(gap)} × {months:.0f} 个月现金缺口"
        )
        return need, detail
    detail = f"初始投入 {fmoney(total)}；悲观情景月净利不为负，暂无需额外补充现金缺口"
    return total, detail


def conditional_statements(
    calc: CalcResult, config: Optional[Mapping[str, Any]] = None
) -> list[str]:
    """条件式建议：「若租金能谈到 X / 若日客流达到 Y，则 …」（只消费 CalcResult 已有数据）。"""
    cfg = config if config is not None else load_profile_rules_config()
    statements: list[str] = []

    # 1) 租金：优先用 T1 的龙卷风数据（低档 = 租金谈降后的月净利）
    rent_tornado = next(
        (item for item in calc.tornado if item.factor in ("monthly_rent", "rent")), None
    )
    if rent_tornado is not None and rent_tornado.low_value < rent_tornado.base_value:
        target_profit = (
            rent_tornado.low_profit
            if rent_tornado.low_profit is not None
            else rent_tornado.low_target
        )
        base_profit = (
            rent_tornado.base_target
            if rent_tornado.base_target is not None
            else calc.monthly_net_profit
        )
        if target_profit is not None:
            statements.append(
                f"若月租金能从约 {fmoney(rent_tornado.base_value)} 谈到约 {fmoney(rent_tornado.low_value)}，"
                f"在其他假设不变的前提下，月净利可能从约 {fmoney(base_profit)} 变为约 {fmoney(target_profit)}。"
            )
    else:
        rent = float((calc.params_snapshot or {}).get("monthly_rent") or 0.0)
        if rent > 0:
            cut = float(config_value(cfg, "advice", "rent_cut_pct_for_hint"))
            new_profit = calc.monthly_net_profit + rent * cut
            statements.append(
                f"若月租金能从约 {fmoney(rent)} 谈到约 {fmoney(rent * (1 - cut))}（降 {cut:.0%}），"
                f"在其他假设不变的前提下，月净利可能从约 {fmoney(calc.monthly_net_profit)} 变为约 {fmoney(new_profit)}。"
            )

    # 2) 日客流：优先用单因素敏感性数据，其次用三情景
    points = sorted(
        (p for p in calc.sensitivity if p.factor == "daily_customers"), key=lambda p: p.value
    )
    if points:
        low, high = points[0], points[-1]
        if low.monthly_net_profit < 0 or low.payback_months is None:
            statements.append(
                f"若日客流降到约 {fnum(low.value, 0)} 人/日，月净利可能变为约 {fmoney(low.monthly_net_profit)}，"
                "静态口径下难以回本。"
            )
        else:
            statements.append(
                f"若日客流降到约 {fnum(low.value, 0)} 人/日，月净利可能约 {fmoney(low.monthly_net_profit)}，"
                f"回本可能拉长到约 {fmonths(low.payback_months)}。"
            )
        if high.payback_months is not None:
            statements.append(
                f"若日客流能做到约 {fnum(high.value, 0)} 人/日，月净利可能约 {fmoney(high.monthly_net_profit)}，"
                f"回本可能缩短到约 {fmonths(high.payback_months)}。"
            )
    else:
        optimistic = calc.get_scenario("optimistic")
        pessimistic = calc.get_scenario("pessimistic")
        if optimistic is not None:
            statements.append(
                f"若日客流达到约 {fnum(optimistic.daily_customers, 0)} 人/日（乐观情景），"
                f"月净利可能约 {fmoney(optimistic.monthly_net_profit)}，回本可能约 {fmonths(optimistic.payback_months)}。"
            )
        if pessimistic is not None:
            statements.append(
                f"若日客流降到约 {fnum(pessimistic.daily_customers, 0)} 人/日（悲观情景），"
                f"月净利可能约 {fmoney(pessimistic.monthly_net_profit)}，回本可能约 {fmonths(pessimistic.payback_months)}。"
            )
    return statements


def build_executive_summary(
    profile: Optional[UserProfile],
    calc: CalcResult,
    revenue: Optional[RevenueEstimate] = None,
    snapshot: Optional[SiteSnapshot] = None,
    risks: Optional[Iterable[RiskItem]] = None,
    *,
    is_mock: bool = False,
    config: Optional[Mapping[str, Any]] = None,
) -> str:
    """执行摘要：条件式/概率式表述 + 阈值对比 + 悲观情景与最坏现金需求 + 条件式建议。"""
    cfg = config if config is not None else load_profile_rules_config()
    risk_preference = profile.risk_preference if profile is not None else None
    pref_label = _RISK_LABELS.get(risk_preference or "", "默认")

    params_snapshot = calc.params_snapshot or {}
    hint_parts: list[str] = []
    rent = params_snapshot.get("monthly_rent")
    if rent:
        hint_parts.append(f"月租金 {fmoney(rent)}")
    days = params_snapshot.get("operating_days_per_month")
    if days:
        hint_parts.append(f"月营业 {fnum(days, 0)} 天")
    if revenue is not None:
        hint_parts.append(
            f"预估日客流 {fpeople(revenue.daily_customers.base)}、客单价 {fmoney(revenue.average_order_value.base)}"
        )
    hint = "、".join(hint_parts) or "当前参数与模型口径"

    payback = calc.payback_months
    if payback is None:
        payback_text = "静态口径下暂不可回本"
    else:
        payback_text = f"静态回本约 {fmonths(payback)}"
    paragraphs: list[str] = [
        (
            f"在当前假设下（{hint}），初始投入约 {fmoney(calc.total_initial_investment)}，"
            f"中性情景月营收约 {fmoney(calc.monthly_revenue)}、月净利约 {fmoney(calc.monthly_net_profit)}"
            f"（净利率 {fpct(calc.profit_margin)}），{payback_text}。"
        )
    ]

    threshold = payback_threshold_months(risk_preference, cfg)
    if payback is None:
        paragraphs.append(
            f"按你（{pref_label}）设定的 {threshold:.0f} 个月回本阈值，当前参数在稳态口径下无法回本，需要先改善收入或成本假设。"
        )
    elif payback <= threshold:
        paragraphs.append(
            f"按你（{pref_label}）设定的 {threshold:.0f} 个月回本阈值，当前回本周期在阈值之内；"
            "但这一结论以客流与成本假设成立为前提。"
        )
    else:
        paragraphs.append(
            f"按你（{pref_label}）设定的 {threshold:.0f} 个月回本阈值，当前回本周期超出阈值，资金占用时间偏长。"
        )

    need, need_detail = worst_case_cash_need(calc, cfg)
    pessimistic = calc.get_scenario("pessimistic")
    if pessimistic is not None:
        paragraphs.append(
            f"压力测试：在悲观情景下月净利约 {fmoney(pessimistic.monthly_net_profit)}、"
            f"回本约 {fmonths(pessimistic.payback_months)}；最坏现金需求估算约 {fmoney(need)}（{need_detail}）。"
        )
    else:
        paragraphs.append(f"最坏现金需求估算约 {fmoney(need)}（{need_detail}）。")

    for statement in conditional_statements(calc, cfg):
        paragraphs.append(statement)

    risk_list = list(risks or [])
    if risk_list:
        high = [r for r in risk_list if r.severity == "high"]
        if high:
            titles = "、".join(r.title for r in high[:3])
            paragraphs.append(
                f"已识别 {len(high)} 项高严重级风险（{titles} 等），请优先查看风险与核实清单。"
            )
        else:
            paragraphs.append(
                f"已识别 {len(risk_list)} 项风险（均为中低严重级），建议逐条完成核实后再决策。"
            )

    if is_mock:
        paragraphs.append(
            "注意：本次位置/营收数据为示例数据（mock），非真实 MCP 取数，结论仅用于演示测算流程。"
        )
    if revenue is not None and revenue.calibration == "uncalibrated":
        paragraphs.append("营收预估未校准（缺少参考店或品类基准），日客流区间的不确定性较大。")

    paragraphs.append(
        "是否开店、是否调整参数，由你结合核实结果自行决定；建议先完成「最值得先核实的三件事」。"
    )
    return "\n\n".join(paragraphs)


#: 风险码 → 优先核实的动作（按顺序匹配，命中即加入候选）
_VERIFY_BY_RISK: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("MOCK_DATA", "SNAPSHOT_MISSING", "LOCATION_UNCALIBRATED"),
        "实地计数工作日与周末的分时段客流（至少 2 个工作日 + 1 个周末），核对客流指数与预估日客流是否吻合",
    ),
    (
        ("BREAK_EVEN_ABOVE_MEDIAN", "BREAK_EVEN_ABOVE_PESSIMISTIC"),
        "用实测客流复核保本客流：确认日客流能否稳定高于保本值，并留出安全边际",
    ),
    (
        ("RENT_RATIO_HIGH", "COST_ITEM_MISSING", "BUDGET_OVER", "WORKING_CAPITAL_LOW"),
        "与房东确认月租金、押金月数、递增条款、免租期与转让费，并确认流动资金可覆盖固定成本",
    ),
    (
        ("COMPETITION_HIGH",),
        "同一时段实地数同类门店数量、排队与出杯/翻台速度，核实竞争密度与客单价假设",
    ),
    (
        (
            "PAYBACK_EXCEEDS_THRESHOLD",
            "PAYBACK_UNRECOVERABLE",
            "PESSIMISTIC_NEGATIVE_PROFIT",
            "NEGATIVE_MONTHLY_CASHFLOW",
        ),
        "复核营收与成本两端：明确客流与客单价依据，同时确认租金、装修与人工的可压缩空间",
    ),
    (
        ("UNCONFIRMED_FIELDS",),
        "逐项确认或修改 AI 推断的字段（预算、面积、租金、人均月薪等），确认后再生成最终版本",
    ),
)


def top_verifications(
    profile: Optional[UserProfile],
    calc: CalcResult,
    revenue: Optional[RevenueEstimate] = None,
    snapshot: Optional[SiteSnapshot] = None,
    risks: Optional[Iterable[RiskItem]] = None,
    *,
    config: Optional[Mapping[str, Any]] = None,
) -> list[str]:
    """「最值得先核实的三件事」：由已触发风险驱动，不足 3 条时用配置默认清单补齐。"""
    cfg = config if config is not None else load_profile_rules_config()
    codes = {r.code for r in (risks or [])}
    out: list[str] = []

    def add(text: str) -> None:
        text = str(text or "").strip()
        if text and text not in out:
            out.append(text)

    for trigger_codes, text in _VERIFY_BY_RISK:
        if len(out) >= 3:
            break
        if codes & set(trigger_codes):
            add(text)

    for text in config_value(cfg, "advice", "default_verifications"):
        if len(out) >= 3:
            break
        add(str(text))
    return out[:3]
