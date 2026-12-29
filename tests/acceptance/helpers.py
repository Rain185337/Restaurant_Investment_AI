"""验收测试共享辅助：mock 数据装载、画像与全链路构建（全部离线）。"""
from __future__ import annotations

from typing import Any, Callable

from ria.calc import compute
from ria.contracts import CalcResult, ProfileRuleOutcome, RevenueEstimate, SiteSnapshot, UserProfile
from ria.location import get_provider
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate
from ria.scenarios import build_plan_draft

MONTH = "202609"
DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)


def load_mock_data() -> dict[str, Any]:
    provider = get_provider("mock", use_cache=False)
    sites = provider.resolve_sites("成都春熙路", city="成都")
    sites_by_type = {site.type: site for site in sites}
    snapshots = {
        store_type: provider.fetch_snapshot(site, MONTH)
        for store_type, site in sites_by_type.items()
    }
    return {
        "provider": provider,
        "sites": sites,
        "sites_by_type": sites_by_type,
        "snapshots": snapshots,
    }


def profile_for(store_type: str = "community", **overrides) -> UserProfile:
    values = dict(
        budget=300000.0,
        city="成都",
        business_district="春熙路" if store_type == "mall" else "建设路",
        category="奶茶",
        brand="示例奶茶",
        store_type=store_type,
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def chain(
    store_type: str, mock_data: dict[str, Any], **profile_overrides
) -> tuple[UserProfile, SiteSnapshot, "CostParams", RevenueEstimate, ProfileRuleOutcome, CalcResult]:
    """完整业务链：模板参数 → 位置营收 → 画像规则 → 测算（mock 快照）。"""
    profile = profile_for(store_type, **profile_overrides)
    snapshot = mock_data["snapshots"][store_type]
    params = build_plan_draft(store_type, profile).params
    est = estimate(snapshot, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    return profile, snapshot, params, est, outcome, calc


def snapshot_with(snapshot: SiteSnapshot, mutate: Callable[[dict[str, Any]], None]) -> SiteSnapshot:
    data = snapshot.to_dict()
    mutate(data)
    return SiteSnapshot.from_dict(data)
