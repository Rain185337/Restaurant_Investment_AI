"""策略模块离线黄金基准评测集与公开数据集适配器单元测试。"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scripts.eval_strategy_benchmark import (
    DEFAULT_BENCHMARK_PATH,
    cosine_similarity,
    evaluate_kaggle_tfi_csv,
    evaluate_koubei_csv,
    evaluate_recruit_csv,
    format_markdown_report,
    load_benchmark_dataset,
    main,
    run_all_benchmarks,
    spearman_rho,
)

FORBIDDEN_WORDS_RE = re.compile(r"保证(?!金)|稳赚|一定赚钱|肯定赚|包赚|必然|绝对")
EXPECTED_CATEGORIES = {"milk_tea", "coffee", "fast_food", "hotpot", "breakfast", "bakery"}


def test_benchmark_dataset_schema_and_category_balance():
    dataset = load_benchmark_dataset(DEFAULT_BENCHMARK_PATH)
    assert dataset["benchmark_id"] == "ria-historical-strategy-benchmark-v1"
    assert "不构成投资建议" in dataset["disclaimer"]

    cases = dataset["cases"]
    assert len(cases) == 16
    pos_cats = {c["category_key"] for c in cases if c["label_group"] == "positive"}
    neg_cats = {c["category_key"] for c in cases if c["label_group"] == "negative"}
    # 6 大核心品类在正样本与负样本中均 100% 覆盖
    assert pos_cats == EXPECTED_CATEGORIES
    assert neg_cats == EXPECTED_CATEGORIES

    raw_text = DEFAULT_BENCHMARK_PATH.read_text(encoding="utf-8")
    assert FORBIDDEN_WORDS_RE.search(raw_text) is None


def test_strategy_benchmark_scorecard_meets_all_baselines(tmp_path: Path):
    result = run_all_benchmarks(DEFAULT_BENCHMARK_PATH, mc_trials=600)

    gate = result["gate_confusion"]
    assert gate["positive_count"] == 9
    assert gate["negative_count"] == 7
    assert gate["healthy_red_fpr"] == 0.0
    assert gate["trap_red_recall"] >= 0.85
    assert gate["expected_risk_hit_rate"] >= 0.85
    assert "N-06" in gate["incremental_p1_p2_caught_case_ids"]

    ue = result["ue_and_lifecycle_fit"]
    assert ue["payback_mae_months"] <= 3.0
    assert ue["margin_mae_pp"] <= 3.0
    assert ue["mc_p10_p90_coverage_rate"] >= 0.80

    rk = result["ranking_and_pareto"]
    assert rk["pairwise_accuracy"] == 1.0
    assert rk["mean_spearman_rho"] >= 0.85
    assert rk["pareto_purity"] == 1.0
    assert rk["e2e_screen_sites_passed"] is True

    cal = result["calibration_feedback_gain"]
    assert cal["unconfirmed_guardrail_passed"] is True
    assert cal["empirical_bayes_relative_mape_reduction"] >= 0.25
    assert cal["reference_store_relative_mape_reduction"] >= 0.50

    audit = result["prior_and_capacity_audit"]
    assert len(audit["category_prior_comparison"]) == 6
    assert any(a["case_id"] == "P-02" for a in audit["capacity_ceiling_alerts"])

    md = format_markdown_report(result)
    assert "餐饮投资策略模块离线基准评测成绩单" in md
    assert FORBIDDEN_WORDS_RE.search(md) is None

    out_json = tmp_path / "scorecard.json"
    rc = main(
        [
            "--benchmark",
            str(DEFAULT_BENCHMARK_PATH),
            "--mc-trials",
            "500",
            "--format",
            "json",
            "--out",
            str(out_json),
        ]
    )
    assert rc == 0
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["gate_confusion"]["trap_red_recall"] == 1.0


def test_external_dataset_adapters_tfi_recruit_and_koubei(tmp_path: Path):
    # 1) Kaggle TFI mini train.csv
    tfi_csv = tmp_path / "tfi_train.csv"
    tfi_csv.write_text(
        "Id,Open Date,City,City Group,Type,P1,P2,P6,P14,P28,revenue\n"
        "0,01/01/2023,Istanbul,Big Cities,IL,2,2.0,2,0,1.0,2100000\n"
        "1,02/01/2023,Istanbul,Big Cities,FC,6,5.5,5,1,4.0,4800000\n"
        "2,03/01/2023,Ankara,Big Cities,IL,12,7.5,8,2,8.0,7900000\n"
        "3,04/01/2023,Izmir,Big Cities,IL,9,6.0,6,1,6.0,6100000\n",
        encoding="utf-8",
    )
    tfi_res = evaluate_kaggle_tfi_csv(tfi_csv)
    assert tfi_res["mean_spearman_rho"] is not None
    assert tfi_res["mean_spearman_rho"] > 0.8

    # 2) Kaggle Recruit mini air_visit_data.csv (12 个月满周期 + 高于中位先验用于校准回测)
    recruit_visit = tmp_path / "air_visit_data.csv"
    recruit_store = tmp_path / "air_store_info.csv"
    recruit_store.write_text(
        "air_store_id,air_genre_name,air_area_name,latitude,longitude\n"
        "air_01,Cafe/Sweets,Tokyo,35.68,139.76\n"
        "air_02,Izakaya,Osaka,34.69,135.50\n"
        "air_03,Dining bar,Tokyo,35.67,139.75\n",
        encoding="utf-8",
    )
    lines = ["air_store_id,visit_date,visitors"]
    for sid, base_v in (("air_01", 20), ("air_02", 45), ("air_03", 85)):
        for m in range(1, 13):
            for d in range(1, 13):
                dt = f"2025-{m:02d}-{d:02d}"
                seasonal_v = int(round(base_v * (1.0 + 0.04 * (m - 6))))
                lines.append(f"{sid},{dt},{seasonal_v}")
    recruit_visit.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rec_res = evaluate_recruit_csv(recruit_visit, recruit_store)
    assert rec_res["total_stores"] == 3
    assert rec_res["calibrated_stores_ge_6m"] == 3
    assert rec_res["genres_loaded"] == 3
    assert rec_res["empirical_seasonality_curve"] is not None
    assert len(rec_res["empirical_seasonality_curve"]) == 12
    assert rec_res["relative_mape_reduction"] is not None
    assert rec_res["relative_mape_reduction"] > 0.15

    # 3) Aliyun Tianchi Koubei mini daily CSV
    koubei_csv = tmp_path / "koubei_daily.csv"
    k_lines = ["shop_id,date,visitors,cate_name,per_pay"]
    for m in range(1, 7):
        for d in range(1, 11):
            k_lines.append(f"shop_tea_1,2026-{m:02d}-{d:02d},360,奶茶,16")
            k_lines.append(f"shop_bf_2,2026-{m:02d}-{d:02d},290,早餐,9")
    koubei_csv.write_text("\n".join(k_lines) + "\n", encoding="utf-8")
    kb_res = evaluate_koubei_csv(koubei_csv)
    assert kb_res["evaluated_shops_ge_5m"] == 2
    assert kb_res["relative_mape_reduction"] is not None
    assert kb_res["relative_mape_reduction"] > 0.15


def test_stat_helpers_edge_cases():
    assert spearman_rho([1.0], [1.0]) is None
    assert spearman_rho([2.0, 2.0, 2.0], [1.0, 2.0, 3.0]) is None
    assert spearman_rho([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]) == pytest.approx(1.0)
    assert cosine_similarity([], []) is None
    assert cosine_similarity([0.0, 0.0], [1.0, 2.0]) is None
    assert cosine_similarity([1.0, 1.0], [2.0, 2.0]) == pytest.approx(1.0)
