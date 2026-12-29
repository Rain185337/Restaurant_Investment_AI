"""T6 结论建议 / 措辞软化单测（tests/unit/test_report_advice.py）。

覆盖 D6 相关：`soften_absolute_wording` 的否定句中性化（「不是保证值」→「不构成承诺」）、
禁用词全覆盖、行业术语「保证金」不被误改、幂等性；
以及 `config/profile_rules.yaml` 与「最值得先核实的三件事」默认文案不含禁用词。
"""
from __future__ import annotations

from ria.contracts import CalcResult
from ria.report.advice import (
    FORBIDDEN_ABSOLUTE_WORDS,
    soften_absolute_wording,
    top_verifications,
)
from ria.report.config import CONFIG_PATH, config_value, load_profile_rules_config
from tests.fixtures.samples import sample_user_profile


def _forbidden_hits(text: str) -> list[str]:
    return [word for word in FORBIDDEN_ABSOLUTE_WORDS if word in text]


# ---------------------------------------------------------------------------
# soften_absolute_wording
# ---------------------------------------------------------------------------


def test_negated_guarantee_phrase_becomes_neutral_not_awkward():
    assert soften_absolute_wording("为估算区间，不是保证值") == "为估算区间，不构成承诺"
    assert soften_absolute_wording("输出低/中/高区间，不是保证值。") == "输出低/中/高区间，不构成承诺。"
    softened = soften_absolute_wording("日客流、客单价、月营收均为估算区间，不是保证值。")
    assert "不是承诺值" not in softened
    assert "不构成承诺" in softened
    assert _forbidden_hits(softened) == []
    # 口径与文字主体不变
    assert softened.startswith("日客流、客单价、月营收均为估算区间")


def test_soften_removes_every_forbidden_word():
    raw = "稳赚不赔，保证收益，一定赚钱，肯定赚，包赚，必然盈利，绝对可靠，无法保证，不能保证，不保证"
    out = soften_absolute_wording(raw)
    assert _forbidden_hits(out) == [], out
    assert "稳健获利" in out and "更可能获利" in out and "可能获利" in out


def test_soften_keeps_deposit_domain_term():
    # 行业术语「加盟保证金/履约金」不属于绝对化承诺措辞，不得被误改写
    assert soften_absolute_wording("加盟保证金/履约金") == "加盟保证金/履约金"
    assert soften_absolute_wording("核实加盟保证金条款") == "核实加盟保证金条款"
    # 但「保证金」之外的保证用法仍要软化
    mixed = soften_absolute_wording("加盟保证金不是保证收益")
    assert "保证收益" not in mixed
    assert "不构成承诺" in mixed
    assert "加盟保证金" in mixed


def test_soften_is_idempotent():
    for raw in (
        "为估算区间，不是保证值",
        "稳赚不赔，保证收益，必然盈利",
        "加盟保证金/履约金与加盟费",
        "绝对可靠，包赚，一定赚钱，肯定赚",
        "无禁用词的普通文本",
    ):
        once = soften_absolute_wording(raw)
        assert soften_absolute_wording(once) == once


def test_soften_handles_none_and_empty():
    assert soften_absolute_wording(None) == ""
    assert soften_absolute_wording("") == ""
    assert soften_absolute_wording("示例数据（mock）") == "示例数据（mock）"


# ---------------------------------------------------------------------------
# 配置与默认核实清单不得含禁用词
# ---------------------------------------------------------------------------


def test_config_profile_rules_values_have_no_forbidden_words():
    cfg = load_profile_rules_config()
    dumped = repr(cfg)
    assert _forbidden_hits(dumped) == []
    for text in config_value(cfg, "advice", "default_verifications"):
        assert _forbidden_hits(str(text)) == []
    assert CONFIG_PATH.is_file()


def test_top_verifications_default_fallback_has_no_forbidden_words():
    bare = CalcResult(
        total_initial_investment=100000.0,
        monthly_revenue=50000.0,
        monthly_total_cost=40000.0,
        monthly_net_profit=10000.0,
        payback_months=10.0,
        cumulative_payback_month=10.0,
        break_even_daily_customers=50.0,
        fixed_monthly_costs=20000.0,
    )
    items = top_verifications(sample_user_profile(), bare, risks=[])
    assert len(items) == 3
    joined = "\n".join(items)
    assert _forbidden_hits(joined) == []
    assert "保证金" not in joined
