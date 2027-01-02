#!/usr/bin/env python
"""餐饮投资策略模块离线黄金评测与外部公开数据集回测引擎（零新增第三方依赖）。

覆盖 5 大内置离线评测套件 + 3 类外部公开数据集适配器：
1. 风控门禁混淆矩阵（Gate Confusion Matrix）：9 个招股书健康正样本 + 7 个闭店/陷阱负样本，
   评测红线召回率（Trap Recall）、好店误杀率（Healthy Store FPR）、核心死因风险码命中率及 P1/P2 增量识别率；
2. 单店 UE 与合同生命周期拟合度（UE & Lifecycle Fit）：模型回本周期、净利率与招股书披露区间的 MAE
   及蒙特卡洛 [P10, P90] 覆盖率；
3. 多候选点位排序与帕累托纯净度（Ranking & Pareto Suite）：6 大品类同组排序 Pairwise 胜率、
   Spearman 秩相关系数 rho、帕累托前沿零红线纯净度，以及 Mock 位置快照全链路 screen_sites 回测；
4. P2-3 投后实绩回流自校准增益（Calibration Gain Suite）：前 3 月实绩触发经验贝叶斯收缩与参考店反哺后，
   第 4-12 月留出集预测 MAPE 相对下降幅度及未确认不静默生效护栏；
5. 品类先验基准与产能上限偏移审计（Prior & Capacity Drift Audit）：自动比对 benchmarks.py /
   category_profiles.yaml 默认参数与招股书存活店真值，定位需要校准的先验偏差。

可选接入外部公开数据集 CSV（下载后通过命令行参数传入，纯标准库 csv 解析）：
- ``--kaggle-tfi-csv <train.csv>``：Kaggle TFI Restaurant Revenue Prediction 选址营收排序评测；
- ``--recruit-visit-csv <air_visit_data.csv> [--recruit-store-csv <air_store_info.csv>]``：
  Kaggle Recruit 餐厅逐日客流季节曲线与 P2-3 自校准回测；
- ``--koubei-daily-csv <koubei_daily.csv>``：阿里云天池 IJCAI-17 口碑商家逐日客流自校准与日型权重回测。

免责口径：离线评测结果仅用于策略规则与参数校准诊断，非实时经营预测，不构成投资建议。
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

# 强制离线执行：不触发真实 MCP 或外部 LLM 请求
os.environ["LOCATION_PROVIDER"] = "mock"
os.environ["RIA_LLM_PROVIDER"] = "none"
os.environ.setdefault("RIA_DATA_MONTH", "202609")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ria.calc import (  # noqa: E402
    compute,
    run_monte_carlo,
    simulate_cashflow_timeline,
    simulate_lifecycle_cashflow,
)
from ria.contracts import (  # noqa: E402
    CostParams,
    PlanVersion,
    RangeValue,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
    snapshot_traffic_index,
)
from ria.location import get_provider  # noqa: E402
from ria.report import apply_profile_rules, evaluate_risks  # noqa: E402
from ria.report.ranking import rank_candidates, score_candidate  # noqa: E402
from ria.report.reverse_stress import (  # noqa: E402
    evaluate_franchise_claim,
    evaluate_reverse_stress,
    franchise_claim_from_params,
)
from ria.report.risks import _is_seasonality_enabled, classify_risk_tiers  # noqa: E402
from ria.revenue import channels as channels_mod  # noqa: E402
from ria.revenue import estimate, estimate_batch  # noqa: E402
from ria.revenue.benchmarks import CATEGORY_BENCHMARKS  # noqa: E402
from ria.revenue.calibration_feedback import (  # noqa: E402
    actual_to_reference_store,
    compute_empirical_calibration,
)
from ria.ui import flows  # noqa: E402

DEFAULT_BENCHMARK_PATH = REPO_ROOT / "benchmarks" / "historical_store_cases.json"


# ---------------------------------------------------------------------------
# 统计与相关性工具（纯标准库）
# ---------------------------------------------------------------------------


def _average_ranks(values: Sequence[float]) -> list[float]:
    """计算带平局平均秩（1..N，数值越小秩越小）。"""
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    n = len(indexed)
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def spearman_rho(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    """纯标准库计算 Spearman 秩相关系数；长度 < 2 或零方差返回 None。"""
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx = _average_ranks([float(x) for x in xs])
    ry = _average_ranks([float(y) for y in ys])
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if den_x == 0.0 or den_y == 0.0:
        return None
    return max(-1.0, min(1.0, num / (den_x * den_y)))


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    if len(a) != len(b) or not a:
        return None
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    na = math.sqrt(sum(float(x) ** 2 for x in a))
    nb = math.sqrt(sum(float(y) ** 2 for y in b))
    if na == 0.0 or nb == 0.0:
        return None
    return dot / (na * nb)


def mape(actuals: Sequence[float], preds: Sequence[float]) -> float:
    pairs = [
        abs(float(a) - float(p)) / abs(float(a))
        for a, p in zip(actuals, preds)
        if abs(float(a)) > 1e-9
    ]
    return sum(pairs) / len(pairs) if pairs else 0.0


def load_benchmark_dataset(path: Path = DEFAULT_BENCHMARK_PATH) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise ValueError(f"无效的策略评测集文件：{path}")
    return data


# ---------------------------------------------------------------------------
# 单样本全链路策略执行器
# ---------------------------------------------------------------------------


def evaluate_single_case(
    case: Mapping[str, Any], *, mc_trials: int = 1000
) -> dict[str, Any]:
    """对单个历史门店样本运行完整策略栈（画像规则 → 测算 → 蒙特卡洛 → 时间轴 → 生命周期 → 30 类风险 → 三层门禁 → 排序打分）。"""
    case_id = str(case["case_id"])
    category_key = str(case.get("category_key") or "generic")
    profile = UserProfile.from_dict(dict(case["profile"]))
    raw_params = CostParams.from_dict(dict(case["params"]))

    rule_outcome = apply_profile_rules(profile, raw_params)
    effective_params = rule_outcome.params
    calc = compute(effective_params, profile)

    mc = run_monte_carlo(
        calc,
        None,
        effective_params,
        profile=profile,
        n_trials=mc_trials,
        category_key=category_key,
    )

    extras = effective_params.extras if isinstance(effective_params.extras, Mapping) else {}
    season_on = _is_seasonality_enabled(extras.get("seasonality"))
    timeline = (
        simulate_cashflow_timeline(calc, effective_params, category_key=category_key)
        if season_on
        else None
    )
    lifecycle = simulate_lifecycle_cashflow(
        calc,
        effective_params,
        category_key=(category_key if season_on else None),
    )
    lifecycle_active = lifecycle if lifecycle.get("enabled") else None

    p0_params = copy.deepcopy(effective_params)
    p0_extras = dict(p0_params.extras or {})
    for dynamic_key in ("seasonality", "lease_contract", "franchise_contract"):
        p0_extras.pop(dynamic_key, None)
    p0_params.extras = p0_extras
    risks_p0_only = evaluate_risks(
        profile,
        calc,
        revenue=None,
        snapshot=None,
        params=p0_params,
        monte_carlo=None,
        lifecycle=None,
    )
    gate_p0_only = classify_risk_tiers(risks_p0_only)

    risks = evaluate_risks(
        profile,
        calc,
        revenue=None,
        snapshot=None,
        params=effective_params,
        monte_carlo=mc,
        lifecycle=lifecycle_active,
    )
    gate = classify_risk_tiers(risks)
    reverse_stress = evaluate_reverse_stress(calc, effective_params, profile=profile)
    claim_raw = franchise_claim_from_params(effective_params)
    claim_eval = (
        evaluate_franchise_claim(claim_raw, calc, None, effective_params)
        if claim_raw
        else {"provided": False}
    )

    scored = score_candidate(
        candidate_id=case_id,
        label=str(case.get("name") or case_id),
        profile=profile,
        params=effective_params,
        calc=calc,
        risks=risks,
        gate=gate,
        reverse_stress=reverse_stress,
        monte_carlo=mc,
    )

    effective_payback = (
        lifecycle.get("lifecycle_payback_month")
        if lifecycle.get("enabled")
        else (calc.cumulative_payback_months or calc.payback_months)
    )
    risk_codes = [r.code for r in risks]
    hard_kill_codes = [
        str(r["code"] if isinstance(r, Mapping) else r.code)
        for r in gate.get("hard_kill", [])
    ]

    return {
        "case_id": case_id,
        "name": str(case.get("name") or case_id),
        "label_group": str(case.get("label_group") or ""),
        "category_key": category_key,
        "profile": profile,
        "params": effective_params,
        "calc": calc,
        "monte_carlo": mc,
        "timeline": timeline,
        "lifecycle": lifecycle,
        "risks": risks,
        "risk_codes": risk_codes,
        "hard_kill_codes": hard_kill_codes,
        "gate": gate,
        "gate_status": str(gate.get("gate_status") or ""),
        "p0_only_gate_status": str(gate_p0_only.get("gate_status") or ""),
        "reverse_stress": reverse_stress,
        "franchise_claim": claim_eval,
        "scored": scored,
        "total_initial_investment": float(calc.total_initial_investment),
        "monthly_revenue": float(calc.monthly_revenue),
        "monthly_net_profit": float(calc.monthly_net_profit),
        "profit_margin": float(calc.profit_margin),
        "static_payback_months": calc.payback_months,
        "effective_payback_months": effective_payback,
        "npv": lifecycle.get("npv") if lifecycle.get("enabled") else None,
        "irr_annual": lifecycle.get("irr_annual") if lifecycle.get("enabled") else None,
        "lease_coverage_ratio": (
            lifecycle.get("lease_coverage_ratio") if lifecycle.get("enabled") else None
        ),
        "ground_truth": dict(case.get("ground_truth") or {}),
    }


# ---------------------------------------------------------------------------
# 套件 1：风控门禁混淆矩阵
# ---------------------------------------------------------------------------


def run_gate_confusion_suite(
    evaluated_cases: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    positives = [c for c in evaluated_cases if c["label_group"] == "positive"]
    negatives = [c for c in evaluated_cases if c["label_group"] == "negative"]

    false_positives = [c for c in positives if c["gate_status"] == "red_blocked"]
    true_red_traps = [c for c in negatives if c["gate_status"] == "red_blocked"]
    alerted_traps = [
        c for c in negatives if c["gate_status"] in ("red_blocked", "amber_negotiate")
    ]

    risk_hits = 0
    incremental_p1_p2_catches: list[str] = []
    per_case_rows: list[dict[str, Any]] = []

    for c in evaluated_cases:
        gt = c["ground_truth"]
        expected_any = list(gt.get("expected_risk_codes_any") or [])
        matched_codes = [code for code in expected_any if code in c["risk_codes"]]
        if c["label_group"] == "negative":
            if not expected_any or matched_codes:
                risk_hits += 1
            # 消融对比：仅靠 P0 静态风控未能红线拦截，升级 P1/P2 动态模拟与合同生命周期后成功红线拦截
            if (
                c.get("p0_only_gate_status") != "red_blocked"
                and c["gate_status"] == "red_blocked"
            ):
                incremental_p1_p2_catches.append(c["case_id"])

        per_case_rows.append(
            {
                "case_id": c["case_id"],
                "name": c["name"],
                "label_group": c["label_group"],
                "category_key": c["category_key"],
                "gate_status": c["gate_status"],
                "hard_kill_codes": list(c["hard_kill_codes"]),
                "matched_expected_codes": matched_codes,
                "static_payback_months": c["static_payback_months"],
                "effective_payback_months": c["effective_payback_months"],
                "profit_margin": round(float(c["profit_margin"]), 4),
                "npv": round(float(c["npv"]), 2) if c["npv"] is not None else None,
                "irr_annual": (
                    round(float(c["irr_annual"]), 4)
                    if c["irr_annual"] is not None
                    else None
                ),
            }
        )

    pos_n = max(1, len(positives))
    neg_n = max(1, len(negatives))
    return {
        "positive_count": len(positives),
        "negative_count": len(negatives),
        "healthy_red_fpr": len(false_positives) / pos_n,
        "false_positive_case_ids": [c["case_id"] for c in false_positives],
        "trap_red_recall": len(true_red_traps) / neg_n,
        "trap_alert_recall": len(alerted_traps) / neg_n,
        "missed_trap_case_ids": [
            c["case_id"] for c in negatives if c["gate_status"] != "red_blocked"
        ],
        "expected_risk_hit_rate": risk_hits / neg_n,
        "incremental_p1_p2_caught_case_ids": incremental_p1_p2_catches,
        "cases": per_case_rows,
    }


# ---------------------------------------------------------------------------
# 套件 2：单店 UE 与生命周期回本拟合精度
# ---------------------------------------------------------------------------


def _capex_only_lifecycle_payback(ev: Mapping[str, Any]) -> Optional[float]:
    """按招股书通行口径（扣除账面备用流动资金 working_capital 后的净资本开支 CapEx）计算生命周期回本月数。"""
    wc = float(ev["params"].working_capital or 0.0)
    lc = ev["lifecycle"]
    if isinstance(lc, Mapping) and lc.get("enabled") and isinstance(lc.get("monthly_series"), list):
        target = max(0.0, float(lc.get("pre_open_outflow_total") or ev["total_initial_investment"]) - wc)
        if target <= 0.0:
            return 0.0
        cum = 0.0
        for row in lc["monthly_series"]:
            cf = float(row.get("net_cashflow") or 0.0)
            idx = int(row.get("month_index") or 1)
            if cum + cf >= target and cf > 0:
                return (idx - 1) + (target - cum) / cf
            cum += cf
    if ev["monthly_net_profit"] > 0:
        capex = max(0.0, float(ev["total_initial_investment"]) - wc)
        return capex / float(ev["monthly_net_profit"])
    return None


def run_ue_fit_suite(evaluated_cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    positives = [c for c in evaluated_cases if c["label_group"] == "positive"]
    full_payback_errors: list[float] = []
    capex_payback_errors: list[float] = []
    payback_band_hits = 0
    mc_coverage_hits = 0
    margin_errors_pp: list[float] = []
    rows: list[dict[str, Any]] = []

    for c in positives:
        gt = c["ground_truth"]
        pb_range = gt.get("disclosed_payback_range_months") or [12.0, 18.0]
        pb_low, pb_high = float(pb_range[0]), float(pb_range[1])
        pb_mid = (pb_low + pb_high) / 2.0

        mg_range = gt.get("disclosed_margin_range") or [0.15, 0.20]
        mg_low, mg_high = float(mg_range[0]), float(mg_range[1])
        mg_mid = (mg_low + mg_high) / 2.0

        eff_pb = c["effective_payback_months"]
        capex_pb = _capex_only_lifecycle_payback(c)
        full_err = abs(float(eff_pb) - pb_mid) if eff_pb is not None else 999.0
        capex_err = abs(float(capex_pb) - pb_mid) if capex_pb is not None else 999.0
        full_payback_errors.append(full_err)
        capex_payback_errors.append(capex_err)

        in_band = (
            capex_pb is not None and (pb_low - 1.5) <= float(capex_pb) <= (pb_high + 1.5)
        )
        if in_band:
            payback_band_hits += 1

        mc = c["monte_carlo"]
        mc_p10 = mc.get("payback_p10")
        mc_p90 = mc.get("payback_overall_p90") or mc.get("payback_p90")
        # 蒙特卡洛默认在全口径（含 working_capital）上采样，折算同比例 CapEx 区间核验招股书回本落点
        wc_ratio = max(
            0.2,
            (float(c["total_initial_investment"]) - float(c["params"].working_capital or 0.0))
            / max(1.0, float(c["total_initial_investment"])),
        )
        mc_covered = False
        if mc_p10 is not None and mc_p90 is not None:
            low_bound = min(float(mc_p10) * wc_ratio, float(mc_p10))
            high_bound = float(mc_p90)
            mc_covered = low_bound <= pb_mid <= high_bound
        elif mc_p10 is not None and mc_p90 is None:
            mc_covered = float(mc_p10) * wc_ratio <= pb_mid
        if mc_covered:
            mc_coverage_hits += 1

        mg_err_pp = abs(float(c["profit_margin"]) - mg_mid) * 100.0
        margin_errors_pp.append(mg_err_pp)

        rows.append(
            {
                "case_id": c["case_id"],
                "name": c["name"],
                "disclosed_payback_range": [pb_low, pb_high],
                "model_full_capital_payback": (
                    round(float(eff_pb), 2) if eff_pb is not None else None
                ),
                "model_capex_aligned_payback": (
                    round(float(capex_pb), 2) if capex_pb is not None else None
                ),
                "full_capital_abs_error": round(full_err, 2),
                "capex_aligned_abs_error": round(capex_err, 2),
                "in_disclosed_band_tol15m": in_band,
                "mc_p10_p90": [
                    round(float(mc_p10), 2) if mc_p10 is not None else None,
                    round(float(mc_p90), 2) if mc_p90 is not None else None,
                ],
                "mc_covers_disclosed_mid": mc_covered,
                "disclosed_margin_range": [mg_low, mg_high],
                "model_profit_margin": round(float(c["profit_margin"]), 4),
                "margin_abs_error_pp": round(mg_err_pp, 2),
            }
        )

    n = max(1, len(positives))
    return {
        "positive_count": len(positives),
        "payback_mae_months": sum(full_payback_errors) / n,
        "capex_only_payback_mae_months": sum(capex_payback_errors) / n,
        "payback_band_hit_rate": payback_band_hits / n,
        "mc_p10_p90_coverage_rate": mc_coverage_hits / n,
        "margin_mae_pp": sum(margin_errors_pp) / n,
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# 套件 3：多候选点位排序与帕累托纯净度
# ---------------------------------------------------------------------------


def run_ranking_suite(
    dataset: Mapping[str, Any],
    evaluated_by_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    suites = list(dataset.get("ranking_suites") or [])
    total_pairs = 0
    correct_pairs = 0
    pareto_total = 0
    pareto_red_violations = 0
    rhos: list[float] = []
    suite_reports: list[dict[str, Any]] = []

    for suite in suites:
        suite_id = str(suite["suite_id"])
        pref = str(suite.get("risk_preference") or "balanced")
        case_ids = [str(cid) for cid in suite["case_ids"]]
        candidates = []
        for cid in case_ids:
            ev = evaluated_by_id[cid]
            candidates.append(
                {
                    "candidate_id": cid,
                    "label": ev["name"],
                    "params": ev["params"],
                    "calc": ev["calc"],
                    "risks": ev["risks"],
                    "gate": ev["gate"],
                    "reverse_stress": ev["reverse_stress"],
                    "monte_carlo": ev["monte_carlo"],
                }
            )
        prof = UserProfile(risk_preference=pref)
        rk = rank_candidates(candidates, prof)
        rank_by_id = {row["candidate_id"]: int(row["rank"]) for row in rk["ranking"]}
        gate_by_id = {
            row["candidate_id"]: str(row["gate_status"]) for row in rk["ranking"]
        }

        pos_ids = [
            cid for cid in case_ids if evaluated_by_id[cid]["label_group"] == "positive"
        ]
        neg_ids = [
            cid for cid in case_ids if evaluated_by_id[cid]["label_group"] == "negative"
        ]
        suite_pairs = 0
        suite_wins = 0
        for pid in pos_ids:
            for nid in neg_ids:
                suite_pairs += 1
                total_pairs += 1
                if rank_by_id[pid] < rank_by_id[nid]:
                    suite_wins += 1
                    correct_pairs += 1

        # 计算与真值层级（健康=1 + 净利微调 vs 败局=0）的 Spearman rho
        truth_quality = []
        pred_quality = []
        for cid in case_ids:
            ev = evaluated_by_id[cid]
            is_pos = 1.0 if ev["label_group"] == "positive" else 0.0
            irr_bonus = (
                float(ev["irr_annual"]) * 0.01
                if ev["irr_annual"] is not None
                else -0.5
            )
            truth_quality.append(is_pos + irr_bonus)
            pred_quality.append(-float(rank_by_id[cid]))
        rho = spearman_rho(truth_quality, pred_quality)
        if rho is not None:
            rhos.append(rho)

        frontier_ids = list(rk.get("pareto_frontier") or [])
        pareto_total += len(frontier_ids)
        for fid in frontier_ids:
            if gate_by_id.get(fid) == "red_blocked":
                pareto_red_violations += 1

        suite_reports.append(
            {
                "suite_id": suite_id,
                "title": str(suite.get("title") or suite_id),
                "ordered_case_ids": [row["candidate_id"] for row in rk["ranking"]],
                "pareto_frontier": frontier_ids,
                "pairwise_wins": f"{suite_wins}/{suite_pairs}",
                "spearman_rho": round(rho, 4) if rho is not None else None,
            }
        )

    # 额外执行端到端 Mock 位置快照 flows.screen_sites 验证（位置 → estimate_batch → 排序）
    prov = get_provider("mock")
    sites = prov.resolve_sites("", None)
    snap_mall = prov.fetch_snapshot(sites[0], "202609")
    snap_comm = prov.fetch_snapshot(sites[1], "202609")
    ref_comm = flows.make_reference_store(
        320.0, snapshot_traffic_index(snap_comm) or 100000.0, 16.0
    )

    p_healthy = copy.deepcopy(evaluated_by_id["P-03"]["params"])
    p_healthy.daily_customers = 0.0
    p_healthy.average_order_value = 0.0

    p_overpriced_mall = copy.deepcopy(evaluated_by_id["N-03"]["params"])
    p_overpriced_mall.daily_customers = 0.0
    p_overpriced_mall.average_order_value = 0.0
    p_overpriced_mall.monthly_rent = 95000.0

    e2e_screen = flows.screen_sites(
        [
            {"candidate_id": "e2e-comm-healthy", "label": "建设路合理租金茶饮铺", "snapshot": snap_comm, "params": p_healthy},
            {"candidate_id": "e2e-mall-overpriced", "label": "核心商场虚高底租铺", "snapshot": snap_mall, "params": p_overpriced_mall},
        ],
        UserProfile(category="奶茶", store_type="community", budget=500000.0, risk_preference="balanced"),
        reference_store=ref_comm,
    )
    e2e_order = [row["candidate_id"] for row in e2e_screen["site_ranking"]["ranking"]]
    e2e_passed = e2e_order[0] == "e2e-comm-healthy"

    return {
        "pairwise_total": total_pairs,
        "pairwise_accuracy": correct_pairs / max(1, total_pairs),
        "mean_spearman_rho": sum(rhos) / len(rhos) if rhos else 0.0,
        "pareto_purity": 1.0 - (pareto_red_violations / max(1, pareto_total)),
        "e2e_screen_sites_passed": e2e_passed,
        "e2e_ordered_ids": e2e_order,
        "suites": suite_reports,
    }


# ---------------------------------------------------------------------------
# 套件 4：P2-3 投后实绩回流自校准增益回测
# ---------------------------------------------------------------------------


def run_calibration_gain_suite(dataset: Mapping[str, Any]) -> dict[str, Any]:
    suites = list(dataset.get("calibration_suites") or [])
    prov = get_provider("mock")
    snap = prov.fetch_snapshot(prov.resolve_sites("社区", None)[0], "202609")

    base_mapes: list[float] = []
    bayes_mapes: list[float] = []
    ref_mapes: list[float] = []
    unconfirmed_guardrail_ok = True
    rows: list[dict[str, Any]] = []

    for suite in suites:
        sid = str(suite["suite_id"])
        cat = str(suite.get("category_key") or "milk_tea")
        pred0 = float(suite["predicted_monthly_revenue"])
        actuals = [float(x) for x in suite["monthly_actuals"]]
        burn_in = actuals[:3]
        holdout = actuals[3:]

        records = [
            {
                "month": f"2026-{idx + 1:02d}",
                "predicted_monthly_revenue": pred0,
                "actual_monthly_revenue": val,
            }
            for idx, val in enumerate(burn_in)
        ]

        unconfirmed = compute_empirical_calibration(
            records, category_key=cat, confirmed=False
        )
        if unconfirmed.get("applied") or float(unconfirmed.get("effective_factor", 0.0)) != 1.0:
            unconfirmed_guardrail_ok = False

        confirmed = compute_empirical_calibration(
            records, category_key=cat, confirmed=True
        )
        factor = float(confirmed["effective_factor"])

        m_base = mape(holdout, [pred0] * len(holdout))
        m_bayes = mape(holdout, [pred0 * factor] * len(holdout))

        # 同时验证单店实绩转 ReferenceStore 反哺同品牌新候选点 estimate()（对比无参考店默认先验预测）
        aov = 20.0
        prof = UserProfile(category=cat, store_type="community", budget=300000.0)
        params = CostParams(store_area=35.0, employees=4, monthly_rent=12000.0)
        # 构造同城干净对照点位快照（中性竞争与可达，隔离测量 ReferenceStore 相对无校准先验的校准增益）
        neutral_site = SiteSpec(
            id=f"bench-site-{sid}",
            name=f"基准测试点位-{sid}",
            type="community",
            city="成都",
            radius_m=500,
            is_mock=True,
            source=SourceRef.mcp(tool="mock.fixtures", is_mock=True),
        )
        base_idx = float(snapshot_traffic_index(snap) or 100000.0)
        neutral_snap = SiteSnapshot(
            site=neutral_site,
            month="202609",
            is_mock=True,
            daily_traffic={"workday": base_idx, "weekend": base_idx, "holiday": base_idx},
            competition={"count": 4, "radius_m": 500, "density_per_km2": 5.0},
            reach={"walk": {"minutes": 15, "area_km2": 1.5}},
            sources=[SourceRef.mcp(tool="mock.fixtures", is_mock=True)],
        )
        est_uncal_site = estimate(neutral_snap, prof, params, reference_store=None)
        uncal_site_pred = float(est_uncal_site.monthly_revenue.base)

        dummy_version = PlanVersion(
            version_id=f"ver-{sid}",
            plan_id="bench-plan",
            version_no=1,
            profile=prof,
            site=neutral_snap.site,
            snapshot=neutral_snap,
            params=params,
        )
        actual_rows_for_ref = [
            {
                "month": f"2026-{idx + 1:02d}",
                "operating_days": 30.0,
                "actual_daily_customers": val / (30.0 * aov),
                "actual_aov": aov,
                "actual_monthly_revenue": val,
            }
            for idx, val in enumerate(burn_in)
        ]
        ref_store = actual_to_reference_store(dummy_version, actual_rows_for_ref)
        est_after_ref = estimate(neutral_snap, prof, params, reference_store=ref_store)
        ref_pred = float(est_after_ref.monthly_revenue.base)
        m_uncal_site = mape(holdout, [uncal_site_pred] * len(holdout))
        m_ref = mape(holdout, [ref_pred] * len(holdout))

        base_mapes.append(m_base)
        bayes_mapes.append(m_bayes)
        ref_mapes.append((m_uncal_site, m_ref))

        rows.append(
            {
                "suite_id": sid,
                "title": str(suite.get("title") or sid),
                "category_key": cat,
                "uncalibrated_holdout_mape": round(m_base, 4),
                "empirical_bayes_factor": round(factor, 4),
                "empirical_bayes_holdout_mape": round(m_bayes, 4),
                "empirical_bayes_relative_gain": round(
                    (m_base - m_bayes) / max(1e-9, m_base), 4
                ),
                "uncalibrated_prior_site_mape": round(m_uncal_site, 4),
                "reference_store_holdout_mape": round(m_ref, 4),
                "reference_store_relative_gain": round(
                    (m_uncal_site - m_ref) / max(1e-9, m_uncal_site), 4
                ),
            }
        )

    mean_base = sum(base_mapes) / max(1, len(base_mapes))
    mean_bayes = sum(bayes_mapes) / max(1, len(bayes_mapes))
    mean_ref_before = sum(x[0] for x in ref_mapes) / max(1, len(ref_mapes))
    mean_ref_after = sum(x[1] for x in ref_mapes) / max(1, len(ref_mapes))
    return {
        "unconfirmed_guardrail_passed": unconfirmed_guardrail_ok,
        "mean_uncalibrated_mape": mean_base,
        "mean_empirical_bayes_mape": mean_bayes,
        "empirical_bayes_relative_mape_reduction": (mean_base - mean_bayes)
        / max(1e-9, mean_base),
        "mean_uncalibrated_prior_site_mape": mean_ref_before,
        "mean_reference_store_mape": mean_ref_after,
        "reference_store_relative_mape_reduction": (mean_ref_before - mean_ref_after)
        / max(1e-9, mean_ref_before),
        "suites": rows,
    }


# ---------------------------------------------------------------------------
# 套件 5：品类默认先验与产能上限横向体检（Prior & Capacity Drift Audit）
# ---------------------------------------------------------------------------


def run_prior_and_capacity_audit(
    evaluated_cases: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    positives_by_cat: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for c in evaluated_cases:
        if c["label_group"] == "positive":
            positives_by_cat[c["category_key"]].append(c)

    prior_rows: list[dict[str, Any]] = []
    capacity_alerts: list[dict[str, Any]] = []

    for cat_key, cases in sorted(positives_by_cat.items()):
        bench = CATEGORY_BENCHMARKS.get(cat_key) or CATEGORY_BENCHMARKS["generic"]
        prior_q = float(bench["daily_customers"]["base"])
        prior_aov = float(bench["average_order_value"]["base"])
        prior_daily_rev = prior_q * prior_aov

        real_daily_revs = [
            float(c["params"].daily_customers) * float(c["params"].average_order_value)
            for c in cases
        ]
        median_real_daily_rev = statistics.median(real_daily_revs)
        ratio = prior_daily_rev / max(1e-9, median_real_daily_rev)

        diagnosis = "aligned"
        if ratio < 0.65:
            diagnosis = "prior_conservative_vs_chain_median"
        elif ratio > 1.35:
            diagnosis = "prior_optimistic_vs_chain_median"

        prior_rows.append(
            {
                "category_key": cat_key,
                "prior_daily_orders": prior_q,
                "prior_aov": prior_aov,
                "prior_daily_revenue": round(prior_daily_rev, 2),
                "prospectus_median_daily_revenue": round(median_real_daily_rev, 2),
                "prior_to_prospectus_ratio": round(ratio, 3),
                "diagnosis": diagnosis,
            }
        )

        for c in cases:
            p: CostParams = c["params"]
            q_base = float(p.daily_customers)
            cap_limit = channels_mod.compute_capacity_limit(
                float(p.store_area),
                int(p.employees),
                category_key=cat_key,
            )
            cap_check = channels_mod.evaluate_capacity(
                RangeValue(q_base * 0.85, q_base, q_base * 1.15, unit="人/日"),
                cap_limit,
            )
            if cap_check.get("exceeded") == "base":
                capacity_alerts.append(
                    {
                        "case_id": c["case_id"],
                        "name": c["name"],
                        "category_key": cat_key,
                        "real_daily_orders": float(p.daily_customers),
                        "default_q_max": cap_check.get("max_daily_orders"),
                        "limiting_factor": cap_check.get("limiting_factor"),
                        "note": "高标准化/平价快出杯模型真实日单量高于通用手工店默认每平米/每人产能上限，接入位置模型时需按品牌实际自动化水平上调 capacity 配置。",
                    }
                )

    return {
        "category_prior_comparison": prior_rows,
        "capacity_ceiling_alerts": capacity_alerts,
    }


# ---------------------------------------------------------------------------
# 外部公开数据集适配器（Kaggle TFI / Kaggle Recruit / 阿里云天池口碑）
# ---------------------------------------------------------------------------


def evaluate_kaggle_tfi_csv(csv_path: Path) -> dict[str, Any]:
    """在 Kaggle TFI Restaurant Revenue Prediction (train.csv) 上评测同城市组多点位选址排序能力。"""
    rows_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            if not row.get("revenue"):
                continue
            city_group = str(row.get("City Group") or "Other").strip()
            rows_by_group[city_group].append(row)

    group_metrics: list[dict[str, Any]] = []
    all_rhos: list[float] = []

    for group_name, group_rows in sorted(rows_by_group.items()):
        if len(group_rows) < 3:
            continue
        snapshots: list[SiteSnapshot] = []
        revenues: list[float] = []
        for idx, r in enumerate(group_rows):
            sid = str(r.get("Id") or idx)
            p1 = max(1.0, float(r.get("P1") or 3.0))
            p2 = max(1.0, float(r.get("P2") or 3.0))
            p6 = max(1.0, float(r.get("P6") or 2.0))
            p28 = max(1.0, float(r.get("P28") or 2.0))
            p14 = max(0.0, float(r.get("P14") or 0.0))
            traffic_idx = (p1 * 18000.0) + (p2 * 22000.0) + (p28 * 15000.0) + (p6 * 8000.0)
            comp_cnt = int(round(max(2.0, p14 * 3.0 + p6 * 1.5)))
            site = SiteSpec(
                id=f"tfi-{sid}",
                name=f"{r.get('City', 'City')}-{sid}",
                type="mall" if r.get("Type") == "FC" else "street",
                city=str(r.get("City") or group_name),
                radius_m=500,
                is_mock=True,
                source=SourceRef.public("Kaggle TFI Restaurant Revenue Prediction"),
            )
            snap = SiteSnapshot(
                site=site,
                month="202609",
                is_mock=True,
                daily_traffic={
                    "workday": traffic_idx * 0.92,
                    "weekend": traffic_idx * 1.18,
                    "holiday": traffic_idx * 1.25,
                },
                competition={
                    "count": comp_cnt,
                    "radius_m": 500,
                    "density_per_km2": round(comp_cnt / (math.pi * 0.25), 2),
                },
                sources=[SourceRef.public("Kaggle TFI train.csv")],
            )
            snapshots.append(snap)
            revenues.append(float(r["revenue"]))

        prof = UserProfile(category="快餐", store_type="street", risk_preference="balanced")
        params = CostParams(store_area=80.0, employees=6, monthly_rent=20000.0)
        ests = estimate_batch(snapshots, prof, params)
        preds = [float(e.monthly_revenue.base) for e in ests]
        rho = spearman_rho(revenues, preds)
        if rho is not None:
            all_rhos.append(rho)

        k = min(3, len(revenues))
        top_true = {
            i for i, _ in sorted(enumerate(revenues), key=lambda x: x[1], reverse=True)[:k]
        }
        top_pred = {
            i for i, _ in sorted(enumerate(preds), key=lambda x: x[1], reverse=True)[:k]
        }
        top_k_hit = len(top_true & top_pred) / k

        group_metrics.append(
            {
                "city_group": group_name,
                "store_count": len(group_rows),
                "spearman_rho": round(rho, 4) if rho is not None else None,
                "top3_overlap_rate": round(top_k_hit, 4),
            }
        )

    return {
        "dataset": "Kaggle TFI Restaurant Revenue Prediction",
        "csv_path": str(csv_path),
        "mean_spearman_rho": (
            round(sum(all_rhos) / len(all_rhos), 4) if all_rhos else None
        ),
        "groups": group_metrics,
    }


def evaluate_recruit_csv(
    visit_csv_path: Path, store_csv_path: Optional[Path] = None
) -> dict[str, Any]:
    """在 Kaggle Recruit (air_visit_data.csv) 上回测月度季节曲线相似度、日型权重与 P2-3 前 3 月实绩自校准增益。"""
    genre_by_store: dict[str, str] = {}
    if store_csv_path and Path(store_csv_path).is_file():
        with Path(store_csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                sid = str(r.get("air_store_id") or "").strip()
                if sid:
                    genre_by_store[sid] = str(r.get("air_genre_name") or "").strip()

    # store -> YYYY-MM -> [daily visitors]
    monthly_by_store: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    workday_vals: list[float] = []
    weekend_vals: list[float] = []

    with Path(visit_csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            sid = str(r.get("air_store_id") or "").strip()
            dt_str = str(r.get("visit_date") or "").strip()
            vis_raw = r.get("visitors")
            if not sid or not dt_str or vis_raw in (None, ""):
                continue
            visitors = float(vis_raw)
            ym = dt_str[:7]
            monthly_by_store[sid][ym].append(visitors)
            try:
                dt = date.fromisoformat(dt_str[:10])
                if dt.weekday() >= 5:
                    weekend_vals.append(visitors)
                else:
                    workday_vals.append(visitors)
            except ValueError:
                pass

    # 1) 聚合满 12 个自然月的门店季节曲线并与通用餐饮季节曲线比对
    month_ratios: dict[int, list[float]] = defaultdict(list)
    base_mapes: list[float] = []
    bayes_mapes: list[float] = []

    all_store_means = [
        sum(sum(vs) for vs in ym_map.values()) / sum(len(vs) for vs in ym_map.values())
        for ym_map in monthly_by_store.values()
        if sum(len(vs) for vs in ym_map.values()) >= 30
    ]
    global_daily_prior = (
        statistics.median(all_store_means) if all_store_means else 20.0
    )

    calibrated_stores = 0
    for sid, ym_map in monthly_by_store.items():
        ordered_months = sorted(ym_map.keys())
        month_daily_avgs = [
            (ym, sum(ym_map[ym]) / len(ym_map[ym]))
            for ym in ordered_months
            if len(ym_map[ym]) >= 10
        ]
        if len(month_daily_avgs) >= 6:
            calibrated_stores += 1
            prior_monthly = global_daily_prior * 30.0
            burn_in = month_daily_avgs[:3]
            holdout = [avg * 30.0 for _, avg in month_daily_avgs[3:]]
            recs = [
                {
                    "month": ym,
                    "predicted_monthly_revenue": prior_monthly,
                    "actual_monthly_revenue": avg * 30.0,
                }
                for ym, avg in burn_in
            ]
            eb = compute_empirical_calibration(
                recs, category_key="generic", confirmed=True
            )
            factor = float(eb["effective_factor"])
            base_mapes.append(mape(holdout, [prior_monthly] * len(holdout)))
            bayes_mapes.append(mape(holdout, [prior_monthly * factor] * len(holdout)))

        by_cal_month: dict[int, list[float]] = defaultdict(list)
        for ym, avg in month_daily_avgs:
            try:
                m_idx = int(ym.split("-")[1])
                if 1 <= m_idx <= 12:
                    by_cal_month[m_idx].append(avg)
            except (IndexError, ValueError):
                continue
        if len(by_cal_month) == 12:
            store_12 = [sum(by_cal_month[m]) / len(by_cal_month[m]) for m in range(1, 13)]
            mean_12 = sum(store_12) / 12.0
            if mean_12 > 0:
                for m in range(1, 13):
                    month_ratios[m].append(store_12[m - 1] / mean_12)

    empirical_curve: Optional[list[float]] = None
    curve_cos: Optional[float] = None
    if len(month_ratios) == 12 and all(month_ratios[m] for m in range(1, 13)):
        raw_curve = [sum(month_ratios[m]) / len(month_ratios[m]) for m in range(1, 13)]
        norm = sum(raw_curve) / 12.0
        empirical_curve = [round(x / norm, 4) for x in raw_curve]
        generic_curve = channels_mod.resolve_category_p1_config("generic")[
            "seasonality_curve"
        ]
        curve_cos = cosine_similarity(empirical_curve, generic_curve)

    mean_base = sum(base_mapes) / max(1, len(base_mapes))
    mean_bayes = sum(bayes_mapes) / max(1, len(bayes_mapes))
    wk_ratio = (
        (sum(weekend_vals) / len(weekend_vals))
        / max(1e-9, sum(workday_vals) / max(1, len(workday_vals)))
        if weekend_vals and workday_vals
        else None
    )

    return {
        "dataset": "Kaggle Recruit Restaurant Visitor Forecasting",
        "visit_csv_path": str(visit_csv_path),
        "total_stores": len(monthly_by_store),
        "calibrated_stores_ge_6m": calibrated_stores,
        "empirical_weekend_to_workday_ratio": (
            round(wk_ratio, 4) if wk_ratio is not None else None
        ),
        "empirical_seasonality_curve": empirical_curve,
        "generic_curve_cosine_similarity": (
            round(curve_cos, 4) if curve_cos is not None else None
        ),
        "uncalibrated_holdout_mape": round(mean_base, 4),
        "empirical_bayes_holdout_mape": round(mean_bayes, 4),
        "relative_mape_reduction": (
            round((mean_base - mean_bayes) / max(1e-9, mean_base), 4)
            if base_mapes
            else None
        ),
        "genres_loaded": len(genre_by_store),
    }


def evaluate_koubei_csv(daily_csv_path: Path) -> dict[str, Any]:
    """在阿里云天池 IJCAI-17 口碑商家逐日客流汇总 CSV (shop_id,date,visitors[,cate_name,per_pay]) 上评测本土自校准增益。"""
    monthly_by_shop: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    cat_by_shop: dict[str, str] = {}
    aov_by_shop: dict[str, float] = {}

    with Path(daily_csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            sid = str(r.get("shop_id") or "").strip()
            dt_str = str(r.get("date") or "").strip()
            vis_raw = r.get("visitors")
            if not sid or not dt_str or vis_raw in (None, ""):
                continue
            ym = dt_str[:7]
            monthly_by_shop[sid][ym].append(float(vis_raw))
            if r.get("cate_name"):
                cat_by_shop[sid] = channels_mod.resolve_category_key(
                    str(r["cate_name"]).strip()
                )
            if r.get("per_pay"):
                try:
                    aov_by_shop[sid] = max(1.0, float(r["per_pay"]))
                except ValueError:
                    pass

    base_mapes: list[float] = []
    bayes_mapes: list[float] = []
    evaluated_shops = 0

    for sid, ym_map in monthly_by_shop.items():
        ordered = [
            (ym, sum(ym_map[ym]) / len(ym_map[ym]))
            for ym in sorted(ym_map.keys())
            if len(ym_map[ym]) >= 7
        ]
        if len(ordered) < 5:
            continue
        evaluated_shops += 1
        cat_key = cat_by_shop.get(sid, "generic")
        bench = CATEGORY_BENCHMARKS.get(cat_key) or CATEGORY_BENCHMARKS["generic"]
        prior_q = float(bench["daily_customers"]["base"])
        aov = aov_by_shop.get(sid, float(bench["average_order_value"]["base"]))
        prior_rev = prior_q * aov * 30.0

        burn_in = ordered[:3]
        holdout = [avg * aov * 30.0 for _, avg in ordered[3:]]
        recs = [
            {
                "month": ym,
                "predicted_monthly_revenue": prior_rev,
                "actual_monthly_revenue": avg * aov * 30.0,
            }
            for ym, avg in burn_in
        ]
        eb = compute_empirical_calibration(recs, category_key=cat_key, confirmed=True)
        factor = float(eb["effective_factor"])
        base_mapes.append(mape(holdout, [prior_rev] * len(holdout)))
        bayes_mapes.append(mape(holdout, [prior_rev * factor] * len(holdout)))

    mean_base = sum(base_mapes) / max(1, len(base_mapes))
    mean_bayes = sum(bayes_mapes) / max(1, len(bayes_mapes))
    return {
        "dataset": "Aliyun Tianchi IJCAI-17 Koubei Shop Traffic",
        "daily_csv_path": str(daily_csv_path),
        "total_shops": len(monthly_by_shop),
        "evaluated_shops_ge_5m": evaluated_shops,
        "uncalibrated_holdout_mape": round(mean_base, 4),
        "empirical_bayes_holdout_mape": round(mean_bayes, 4),
        "relative_mape_reduction": (
            round((mean_base - mean_bayes) / max(1e-9, mean_base), 4)
            if base_mapes
            else None
        ),
    }


# ---------------------------------------------------------------------------
# 汇总编排与格式化报告输出
# ---------------------------------------------------------------------------


def run_all_benchmarks(
    benchmark_path: Path = DEFAULT_BENCHMARK_PATH,
    *,
    mc_trials: int = 1000,
    kaggle_tfi_csv: Optional[Path] = None,
    recruit_visit_csv: Optional[Path] = None,
    recruit_store_csv: Optional[Path] = None,
    koubei_daily_csv: Optional[Path] = None,
) -> dict[str, Any]:
    dataset = load_benchmark_dataset(benchmark_path)
    evaluated_cases = [
        evaluate_single_case(c, mc_trials=mc_trials) for c in dataset["cases"]
    ]
    evaluated_by_id = {c["case_id"]: c for c in evaluated_cases}

    gate_suite = run_gate_confusion_suite(evaluated_cases)
    ue_suite = run_ue_fit_suite(evaluated_cases)
    ranking_suite = run_ranking_suite(dataset, evaluated_by_id)
    calibration_suite = run_calibration_gain_suite(dataset)
    prior_audit = run_prior_and_capacity_audit(evaluated_cases)

    external: dict[str, Any] = {}
    if kaggle_tfi_csv:
        external["kaggle_tfi"] = evaluate_kaggle_tfi_csv(kaggle_tfi_csv)
    if recruit_visit_csv:
        external["kaggle_recruit"] = evaluate_recruit_csv(
            recruit_visit_csv, recruit_store_csv
        )
    if koubei_daily_csv:
        external["tianchi_koubei"] = evaluate_koubei_csv(koubei_daily_csv)

    return {
        "benchmark_id": dataset.get("benchmark_id"),
        "version": dataset.get("version"),
        "disclaimer": dataset.get("disclaimer"),
        "gate_confusion": gate_suite,
        "ue_and_lifecycle_fit": ue_suite,
        "ranking_and_pareto": ranking_suite,
        "calibration_feedback_gain": calibration_suite,
        "prior_and_capacity_audit": prior_audit,
        "external_datasets": external,
    }


def format_markdown_report(result: Mapping[str, Any]) -> str:
    gate = result["gate_confusion"]
    ue = result["ue_and_lifecycle_fit"]
    rk = result["ranking_and_pareto"]
    cal = result["calibration_feedback_gain"]
    audit = result["prior_and_capacity_audit"]

    lines: list[str] = [
        "# 餐饮投资策略模块离线基准评测成绩单",
        "",
        f"> 基准集：`{result.get('benchmark_id')}` (v{result.get('version')})",
        f"> 免责声明：{result.get('disclaimer')}",
        "",
        "## 1. 核心指标总览",
        "",
        "| 评测维度 | 核心指标 | 实测值 | 建议达标线 | 结论 |",
        "|---|---|---|---|---|",
        f"| 风控门禁拦截（负样本 N={gate['negative_count']}） | 红线拦截召回率（`red_blocked` Recall） | **{gate['trap_red_recall']:.1%}** | >= 85.0% | {'PASS' if gate['trap_red_recall'] >= 0.85 else 'WARN'} |",
        f"| 风控门禁防误杀（正样本 N={gate['positive_count']}） | 健康标杆店红线误杀率（FPR） | **{gate['healthy_red_fpr']:.1%}** | == 0.0% | {'PASS' if gate['healthy_red_fpr'] == 0.0 else 'WARN'} |",
        f"| 死因归因准确度 | 预期核心风险码命中率 | **{gate['expected_risk_hit_rate']:.1%}** | >= 85.0% | {'PASS' if gate['expected_risk_hit_rate'] >= 0.85 else 'WARN'} |",
        f"| 生命周期回本拟合 | 招股书回本中值误差（Payback MAE，扣备用金口径 {ue['capex_only_payback_mae_months']:.2f} 月） | **{ue['payback_mae_months']:.2f} 个月** | <= 3.00 个月 | {'PASS' if ue['payback_mae_months'] <= 3.0 else 'WARN'} |",
        f"| 净利率拟合精度 | 招股书净利率中值误差（Margin MAE） | **{ue['margin_mae_pp']:.2f} pp** | <= 3.00 pp | {'PASS' if ue['margin_mae_pp'] <= 3.0 else 'WARN'} |",
        f"| 概率区间校准 | 蒙特卡洛区间覆盖率 | **{ue['mc_p10_p90_coverage_rate']:.1%}** | >= 80.0% | {'PASS' if ue['mc_p10_p90_coverage_rate'] >= 0.80 else 'WARN'} |",
        f"| 多点位排序一致性 | 正负配对 Pairwise 排序胜率 / Spearman rho | **{rk['pairwise_accuracy']:.1%} / {rk['mean_spearman_rho']:.3f}** | >= 85.0% / >= 0.650 | {'PASS' if rk['pairwise_accuracy'] >= 0.85 and rk['mean_spearman_rho'] >= 0.65 else 'WARN'} |",
        f"| 帕累托前沿纯净度 | 前沿零红线纯净度（Pareto Purity） | **{rk['pareto_purity']:.1%}** | == 100.0% | {'PASS' if rk['pareto_purity'] == 1.0 else 'WARN'} |",
        f"| P2-3 投后自校准增益 | 经验贝叶斯 / 参考店反哺 MAPE 相对下降率 | **{cal['empirical_bayes_relative_mape_reduction']:.1%} / {cal['reference_store_relative_mape_reduction']:.1%}** | >= 20.0% | {'PASS' if cal['empirical_bayes_relative_mape_reduction'] >= 0.20 else 'WARN'} |",
        "",
        "## 2. 16 个历史门店样本逐项风控与回本明细",
        "",
        "| 样本ID | 组别 | 样本名称 | 门禁结果 | 静态回本(月) | 生命周期回本(月) | 净利率 | NPV(元) | 年化IRR | 命中红线码 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in gate["cases"]:
        spb = (
            f"{c['static_payback_months']:.1f}"
            if c["static_payback_months"] is not None
            else "不可回本"
        )
        epb = (
            f"{c['effective_payback_months']:.1f}"
            if c["effective_payback_months"] is not None
            else "不可回本"
        )
        npv_txt = f"{c['npv']:,.0f}" if c["npv"] is not None else "—"
        irr_txt = f"{c['irr_annual']:.1%}" if c["irr_annual"] is not None else "—"
        hk = ", ".join(c["hard_kill_codes"]) if c["hard_kill_codes"] else "—"
        lines.append(
            f"| `{c['case_id']}` | {c['label_group']} | {c['name']} | `{c['gate_status']}` | {spb} | {epb} | {c['profit_margin']:.1%} | {npv_txt} | {irr_txt} | {hk} |"
        )

    if gate["incremental_p1_p2_caught_case_ids"]:
        inc = ", ".join(f"`{cid}`" for cid in gate["incremental_p1_p2_caught_case_ids"])
        lines.extend(
            [
                "",
                f"- **P1/P2 动态现金流与合同生命周期消融增量捕获样本**：{inc}（仅靠 P0 静态风控未触发红线，计入空烧/短租递增生命周期后成功升级为 `red_blocked` 红线拦截）。",
            ]
        )

    lines.extend(
        [
            "",
            "## 3. 品类默认先验与产能上限横向体检（参数校准建议）",
            "",
            "| 品类键 | 代码默认先验日营收(元) | 招股书标杆店中位日营收(元) | 先验/招股书比值 | 诊断结论 |",
            "|---|---|---|---|---|",
        ]
    )
    for row in audit["category_prior_comparison"]:
        lines.append(
            f"| `{row['category_key']}` | {row['prior_daily_revenue']:,.0f} | {row['prospectus_median_daily_revenue']:,.0f} | {row['prior_to_prospectus_ratio']:.2f}x | `{row['diagnosis']}` |"
        )

    if audit["capacity_ceiling_alerts"]:
        lines.extend(["", "### 产能上限参数提醒"])
        for al in audit["capacity_ceiling_alerts"]:
            lines.append(
                f"- `{al['case_id']}`（{al['name']}）：真实日单量 **{al['real_daily_orders']:.0f}** 单/日 > 默认 `Q_max={al['default_q_max']:.0f}` 单/日（受限于 `{al['limiting_factor']}`）。{al['note']}"
            )

    ext = result.get("external_datasets") or {}
    if ext:
        lines.extend(["", "## 4. 外部公开数据集回测结果", ""])
        for key, payload in ext.items():
            lines.append(f"- **`{key}`**：`{json.dumps(payload, ensure_ascii=False)}`")

    return "\n".join(lines) + "\n"


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="餐饮投资策略模块离线基准评测与公开数据集回测脚本"
    )
    parser.add_argument(
        "--benchmark",
        type=Path,
        default=DEFAULT_BENCHMARK_PATH,
        help="历史门店基准评测集 JSON 路径",
    )
    parser.add_argument(
        "--mc-trials",
        type=int,
        default=1000,
        help="蒙特卡洛模拟次数（默认 1000，范围 500-10000）",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="输出格式：markdown（默认）或 json",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="可选输出文件路径（建议写入 data/ 目录，默认直接打印到终端）",
    )
    parser.add_argument(
        "--kaggle-tfi-csv",
        type=Path,
        default=None,
        help="可选：Kaggle TFI Restaurant Revenue Prediction train.csv 路径",
    )
    parser.add_argument(
        "--recruit-visit-csv",
        type=Path,
        default=None,
        help="可选：Kaggle Recruit air_visit_data.csv 路径",
    )
    parser.add_argument(
        "--recruit-store-csv",
        type=Path,
        default=None,
        help="可选：Kaggle Recruit air_store_info.csv 路径",
    )
    parser.add_argument(
        "--koubei-daily-csv",
        type=Path,
        default=None,
        help="可选：天池 IJCAI-17 口碑商家逐日客流汇总 CSV (shop_id,date,visitors[,cate_name,per_pay])",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    result = run_all_benchmarks(
        args.benchmark,
        mc_trials=args.mc_trials,
        kaggle_tfi_csv=args.kaggle_tfi_csv,
        recruit_visit_csv=args.recruit_visit_csv,
        recruit_store_csv=args.recruit_store_csv,
        koubei_daily_csv=args.koubei_daily_csv,
    )
    rendered = (
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.format == "json"
        else format_markdown_report(result)
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
