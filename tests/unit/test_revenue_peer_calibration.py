"""P0-1 相对校准体系单测（AC-1 / AC-2 / AC-3 + peer/district 边界）。

覆盖：
- 围栏面积密度归一化（_compute_scope_area_km2 / _compute_site_density）；
- estimate_batch 多候选点 peer_relative（几何均值锚点、夹紧 [0.55,1.85]、同月/同口径约束）；
- 单点防呆底线（无参考店/锚点/对照点/行政区基准 → uncalibrated + heat=1.0，AC-3）；
- 显式 peer_index_densities 覆盖、参考店优先级、AOI 无面积退回 raw_index + 警告；
- district_relative（snapshot.extra['district_baseline'] + mock provider 可选基准 + 环境开关）。
"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import CostParams, ReferenceStore, SiteSnapshot, SiteSpec, SourceRef, UserProfile
from ria.location import MockLocationProvider, get_provider
from ria.revenue import estimate, estimate_batch
from ria.revenue import model as rmodel
from tests.fixtures.samples import sample_snapshot_mall

MONTH = "202609"


def _profile(store_type: str = "mall", **extra) -> UserProfile:
    return UserProfile(
        budget=300000.0,
        city="成都",
        business_district="春熙路",
        category="奶茶",
        store_type=store_type,
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
        extra=dict(extra),
    )


@pytest.fixture(scope="module")
def t2_snapshots():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
        "community": provider.fetch_snapshot(by_type["community"], MONTH),
    }


def _circle_snapshot(
    *,
    radius_m: float,
    index: float,
    site_id: str,
    store_type: str = "community",
    month: str = MONTH,
    with_hours: bool = False,
) -> SiteSnapshot:
    """最小圆形围栏快照（无竞争/可达数据，便于纯密度对比）。"""
    site = SiteSpec(
        id=site_id,
        name=site_id,
        type=store_type,
        longitude=104.0,
        latitude=30.6,
        radius_m=float(radius_m),
        month=month,
        is_mock=True,
    )
    snap = SiteSnapshot(
        site=site,
        daily_traffic={"workday": float(index), "weekend": float(index), "holiday": float(index)},
        month=month,
        is_mock=True,
    )
    return snap


# ---------------------------------------------------------------------------
# 面积密度归一化
# ---------------------------------------------------------------------------


def test_scope_area_circle_and_polygon_and_override():
    circle = _circle_snapshot(radius_m=1000.0, index=1000.0, site_id="c1")
    assert rmodel._compute_scope_area_km2(circle) == pytest.approx(3.14159265, abs=1e-4)
    circle500 = _circle_snapshot(radius_m=500.0, index=1000.0, site_id="c2")
    assert rmodel._compute_scope_area_km2(circle500) == pytest.approx(0.78539816, abs=1e-4)

    # WKT CIRCLE 优先于 radius_m
    wkt_snap = _circle_snapshot(radius_m=500.0, index=1000.0, site_id="c3")
    wkt_snap.site.wkt = "CIRCLE(104.0000 30.6000, 2000)"
    assert rmodel._compute_scope_area_km2(wkt_snap) == pytest.approx(12.56637, abs=1e-3)

    # WKT POLYGON 面积（约 1km × 1km 的经纬度方框，赤道附近 0.009 x 0.009 度）
    poly = _circle_snapshot(radius_m=100.0, index=1000.0, site_id="c4")
    poly.site.radius_m = None
    poly.site.wkt = "POLYGON((104.0 30.6, 104.01 30.6, 104.01 30.61, 104.0 30.61, 104.0 30.6))"
    area = rmodel._compute_scope_area_km2(poly)
    assert area is not None and 0.9 <= area <= 1.2  # ≈ 1.1132 * cos(30.6°) ≈ 0.958 km²

    # 显式覆盖优先
    override = _circle_snapshot(radius_m=1000.0, index=1000.0, site_id="c5")
    override.extra = {"scope_area_km2": 2.0}
    assert rmodel._compute_scope_area_km2(override) == pytest.approx(2.0)

    # 纯 AOI 无面积元数据 → None
    aoi = SiteSnapshot(
        site=SiteSpec(id="aoi", name="AOI", type="mall", aoi_id="B000A83V2F", month=MONTH),
        month=MONTH,
    )
    assert rmodel._compute_scope_area_km2(aoi) is None
    assert rmodel._compute_site_density(aoi, 5000.0)["basis"] == "raw_index"
    assert "面积缺失" in rmodel._compute_site_density(aoi, 5000.0)["warning"]


def test_site_density_matches_area_ratio(t2_snapshots):
    mall = t2_snapshots["mall"]
    comm = t2_snapshots["community"]
    idx_mall = rmodel._compute_site_index(mall, rmodel._build_config({}))["site_index"]
    idx_comm = rmodel._compute_site_index(comm, rmodel._build_config({}))["site_index"]
    d_mall = rmodel._compute_site_density(mall, idx_mall)
    d_comm = rmodel._compute_site_density(comm, idx_comm)
    assert d_mall["basis"] == "per_km2" and d_comm["basis"] == "per_km2"
    assert d_mall["density"] == pytest.approx(idx_mall / (3.14159265), rel=1e-4)
    # 春熙路 1km 围栏密度高于建设路 500m 围栏（约 2.76 倍）
    ratio = d_mall["density"] / d_comm["density"]
    assert 2.5 <= ratio <= 3.0


# ---------------------------------------------------------------------------
# AC-1：多点位客流排序恢复（peer_relative）
# ---------------------------------------------------------------------------


def test_ac1_estimate_batch_peer_relative_restores_ordering(t2_snapshots):
    snaps = [t2_snapshots["mall"], t2_snapshots["community"]]
    profiles = [_profile("mall"), _profile("community")]
    # 用各自店型 profile 对比批量估算
    ests = estimate_batch(snaps, profiles[0])
    mall_est, comm_est = ests[0], ests[1]

    assert mall_est.calibration == "peer_relative"
    assert comm_est.calibration == "peer_relative"
    for est in ests:
        assert 0.55 - 1e-9 <= est.relative_heat.base <= 1.85 + 1e-9
        assert est.relative_heat.low <= est.relative_heat.base <= est.relative_heat.high
        assert est.capture_rate is None
        assert est.extra["peer_count"] == 2
        assert est.extra["peer_density_basis"] == "per_km2"
        joined = "\n".join(est.warnings)
        assert "多候选点相对热度校准" in joined and "参考店或实地计数核实" in joined

    assert mall_est.relative_heat.base > comm_est.relative_heat.base
    assert mall_est.daily_customers.base > comm_est.daily_customers.base
    assert mall_est.monthly_revenue.base > comm_est.monthly_revenue.base
    # 无失真膨胀：相对热度应等于 (density / geomean)^0.45 夹紧后的值
    d_mall = mall_est.extra["site_index_density"]
    d_comm = comm_est.extra["site_index_density"]
    geo = (d_mall * d_comm) ** 0.5
    expected_mall = min(1.85, max(0.55, (d_mall / geo) ** 0.45))
    assert mall_est.relative_heat.base == pytest.approx(expected_mall, abs=0.002)


# ---------------------------------------------------------------------------
# AC-2：等密度不同半径围栏（原始指数差 4 倍）→ 相对热度误差 < 1%
# ---------------------------------------------------------------------------


def test_ac2_area_normalization_equal_density_different_radius():
    snap_big = _circle_snapshot(radius_m=1000.0, index=4000.0, site_id="big")
    snap_small = _circle_snapshot(radius_m=500.0, index=1000.0, site_id="small")
    # 未归一化时原始指数差 4 倍
    assert snap_big.daily_traffic["workday"] == 4.0 * snap_small.daily_traffic["workday"]
    est_big, est_small = estimate_batch([snap_big, snap_small], _profile("community"))
    assert est_big.calibration == "peer_relative" and est_small.calibration == "peer_relative"
    assert est_big.extra["site_index_density"] == pytest.approx(
        est_small.extra["site_index_density"], rel=1e-6
    )
    rel_err = abs(est_big.relative_heat.base - est_small.relative_heat.base) / est_big.relative_heat.base
    assert rel_err < 0.01
    assert est_big.relative_heat.base == pytest.approx(1.0, abs=1e-6)


# ---------------------------------------------------------------------------
# AC-3：单点防呆底线不退化
# ---------------------------------------------------------------------------


def test_ac3_single_point_remains_uncalibrated_with_factor_one(t2_snapshots):
    for store_type, snap in t2_snapshots.items():
        est = estimate(snap, _profile(store_type))
        assert est.calibration == "uncalibrated"
        assert est.relative_heat.base == pytest.approx(1.0, abs=1e-9)
        assert est.capture_rate is None
        joined = "\n".join(est.warnings)
        assert "未校准" in joined and "相对热度按 1.0" in joined
        # 单元素 batch 也必须保持未校准
        batch_est = estimate_batch([snap], _profile(store_type))[0]
        assert batch_est.calibration == "uncalibrated"
        assert batch_est.relative_heat.base == pytest.approx(1.0, abs=1e-9)


def test_batch_empty_and_input_order_preserved(t2_snapshots):
    assert estimate_batch([], _profile()) == []
    snaps = [t2_snapshots["community"], t2_snapshots["mall"]]
    ests = estimate_batch(snaps, _profile())
    assert len(ests) == 2
    assert ests[0].site_id == snaps[0].site.id
    assert ests[1].site_id == snaps[1].site.id
    assert ests[0].relative_heat.base < ests[1].relative_heat.base


# ---------------------------------------------------------------------------
# 边界：显式 peer 覆盖 / 参考店优先 / 同月 / AOI 无面积 / 不修改入参
# ---------------------------------------------------------------------------


def test_explicit_peer_densities_override_on_single_estimate(t2_snapshots):
    snap = t2_snapshots["mall"]
    params = copy.deepcopy(_profile("mall"))
    # 通过 params.extras["revenue_model"]["peer_index_densities"] 传入对照密度集合
    from ria.contracts import CostParams

    p = CostParams(
        extras={
            "revenue_model": {
                "peer_index_densities": [100000.0, 100000.0],
                "peer_month": MONTH,
            }
        }
    )
    est = estimate(snap, _profile("mall"), p)
    assert est.calibration == "peer_relative"
    density = est.extra["site_index_density"]
    expected = min(1.85, max(0.55, (density / 100000.0) ** 0.45))
    assert est.relative_heat.base == pytest.approx(expected, abs=0.002)
    # 仅 1 个对照点 → 不生效，回退未校准
    p1 = CostParams(extras={"revenue_model": {"peer_index_densities": [100000.0]}})
    assert estimate(snap, _profile("mall"), p1).calibration == "uncalibrated"
    # 非法格式 → 忽略并给出警告
    p_bad = CostParams(extras={"revenue_model": {"peer_index_densities": "bad"}})
    est_bad = estimate(snap, _profile("mall"), p_bad)
    assert est_bad.calibration == "uncalibrated"
    assert any("peer_index_densities" in w for w in est_bad.warnings)


def test_batch_reference_store_still_takes_priority(t2_snapshots):
    mall = t2_snapshots["mall"]
    idx = mall.daily_traffic  # 用 workday 引导参考店指数同尺度
    ref = ReferenceStore(daily_customers=150.0, traffic_index=float(idx["workday"]), store_name="参考店")
    ests = estimate_batch([mall, t2_snapshots["community"]], _profile("mall"), reference_store=ref)
    assert ests[0].calibration == "reference_store"
    assert ests[0].capture_rate is not None


def test_batch_month_mismatch_disables_peer(t2_snapshots):
    mall = copy.deepcopy(t2_snapshots["mall"])
    comm = copy.deepcopy(t2_snapshots["community"])
    comm.month = "202610"
    comm.site.month = "202610"
    ests = estimate_batch([mall, comm], _profile("mall"))
    # 不同月份 → 不能互为对照 → 无其他基准 → uncalibrated
    assert ests[0].calibration == "uncalibrated"
    assert ests[1].calibration == "uncalibrated"


def test_batch_does_not_mutate_input_params(t2_snapshots):
    from ria.contracts import CostParams

    params = CostParams(extras={"revenue_model": {"anchor_traffic_index": None}})
    before = params.to_dict()
    estimate_batch([t2_snapshots["mall"], t2_snapshots["community"]], _profile(), params)
    assert params.to_dict() == before


def test_aoi_without_area_uses_raw_index_with_warning():
    def aoi_snap(site_id: str, index: float) -> SiteSnapshot:
        return SiteSnapshot(
            site=SiteSpec(id=site_id, name=site_id, type="mall", aoi_id=f"AOI-{site_id}", month=MONTH),
            daily_traffic={"workday": index, "weekend": index, "holiday": index},
            month=MONTH,
            is_mock=True,
        )

    ests = estimate_batch([aoi_snap("a", 800.0), aoi_snap("b", 1600.0)], _profile("mall"))
    assert ests[0].calibration == "peer_relative"
    assert ests[0].extra["density_basis"] == "raw_index"
    assert any("统计范围面积缺失" in w for w in ests[0].warnings)
    assert ests[1].relative_heat.base > ests[0].relative_heat.base


# ---------------------------------------------------------------------------
# district_relative（同行政区基准）
# ---------------------------------------------------------------------------


def _snap_with_district_baseline(base: SiteSnapshot, baseline: dict) -> SiteSnapshot:
    snap = copy.deepcopy(base)
    snap.extra = {**dict(snap.extra or {}), "district_baseline": baseline}
    return snap


def test_district_relative_basic_and_monotonic(t2_snapshots):
    snap = copy.deepcopy(t2_snapshots["mall"])
    density = rmodel._compute_site_density(
        snap, rmodel._compute_site_index(snap, rmodel._build_config({}))["site_index"]
    )["density"]
    # 同口径 index_density 基准 = 站点密度的一半 → ratio=2 → heat=2^0.45≈1.366
    half = _snap_with_district_baseline(
        snap, {"index_density": density / 2.0, "month": MONTH, "source": SourceRef.benchmark("示例区基准").to_dict()}
    )
    est_half = estimate(half, _profile("mall"))
    assert est_half.calibration == "district_relative"
    assert est_half.relative_heat.base == pytest.approx(min(1.85, 2.0 ** 0.45), abs=0.002)
    assert any("district_relative" in w or "同行政区" in w for w in est_half.warnings)
    assert est_half.extra["district_baseline_basis"] == "per_km2"
    assert est_half.capture_rate is None
    # 基准越高相对热度越低
    double = _snap_with_district_baseline(snap, {"index_density": density * 2.0, "month": MONTH})
    est_double = estimate(double, _profile("mall"))
    assert est_double.calibration == "district_relative"
    assert est_double.relative_heat.base < est_half.relative_heat.base
    # 极端比例被夹紧到 [0.55, 1.85]
    extreme = _snap_with_district_baseline(snap, {"index_density": density / 1000.0, "month": MONTH})
    est_extreme = estimate(extreme, _profile("mall"))
    assert est_extreme.relative_heat.base == pytest.approx(1.85, abs=0.002)
    assert est_extreme.relative_heat.low >= 0.55 - 1e-9
    assert est_extreme.relative_heat.high <= 1.85 + 1e-9


def test_district_relative_raw_index_and_month_mismatch(t2_snapshots):
    # 纯 AOI 无面积元数据的点位（raw_index 口径）+ 同口径 index 基准
    aoi = SiteSnapshot(
        site=SiteSpec(id="aoi-dist", name="AOI 点位", type="mall", aoi_id="AOI-X", month=MONTH),
        daily_traffic={"workday": 4000.0, "weekend": 4000.0, "holiday": 4000.0},
        month=MONTH,
        is_mock=True,
    )
    est = estimate(
        _snap_with_district_baseline(aoi, {"index": 2000.0, "month": MONTH}),
        _profile("mall"),
    )
    assert est.calibration == "district_relative"
    assert est.extra["district_baseline_basis"] == "raw_index"
    assert est.relative_heat.base == pytest.approx(min(1.85, 2.0 ** 0.45), abs=0.002)

    # 口径不一致（点位 per_km2 密度 vs 基准 raw index）→ 不生效
    snap = copy.deepcopy(t2_snapshots["mall"])
    site_index = rmodel._compute_site_index(snap, rmodel._build_config({}))["site_index"]
    mismatch = estimate(
        _snap_with_district_baseline(snap, {"index": site_index / 2.0, "month": MONTH}),
        _profile("mall"),
    )
    assert mismatch.calibration == "uncalibrated"

    # 月份不一致 → 不生效
    bad_month = estimate(
        _snap_with_district_baseline(snap, {"index_density": 1.0, "month": "202601"}),
        _profile("mall"),
    )
    assert bad_month.calibration == "uncalibrated"
    assert any("月份" in w for w in bad_month.warnings)

    # 无有效数值 → 不生效
    empty = estimate(
        _snap_with_district_baseline(snap, {"month": MONTH}),
        _profile("mall"),
    )
    assert empty.calibration == "uncalibrated"


def test_mock_provider_district_baseline_requires_env_flag(monkeypatch, t2_snapshots):
    provider = MockLocationProvider()
    site = t2_snapshots["mall"].site
    baseline = provider.district_traffic_baseline(str(site.adcode), MONTH)
    assert baseline["index"] > 0 and baseline["month"] == MONTH and baseline["adcode"] == site.adcode
    assert baseline["scope"] == "district_example_mock"
    assert baseline["source"]["is_mock"] is True
    assert "示例" in baseline["source"]["label"]

    # 默认关闭：fetch_snapshot 不附带 district_baseline，estimate 保持 uncalibrated
    monkeypatch.delenv("RIA_LOCATION_DISTRICT_BASELINE", raising=False)
    snap_off = provider.fetch_snapshot(site, MONTH)
    assert "district_baseline" not in snap_off.extra
    assert estimate(snap_off, _profile("mall")).calibration == "uncalibrated"

    # 显式开启：附带示例行政区基准 → district_relative
    monkeypatch.setenv("RIA_LOCATION_DISTRICT_BASELINE", "1")
    snap_on = provider.fetch_snapshot(site, MONTH)
    assert "district_baseline" in snap_on.extra
    est = estimate(snap_on, _profile("mall"))
    assert est.calibration == "district_relative"
    assert est.extra["district_baseline_basis"] == "per_km2"
    assert 0.55 <= est.relative_heat.base <= 1.85


def test_district_baseline_invalid_adcode_and_unknown_raises():
    from ria.contracts import RiaNotFoundError, RiaValidationError
    from ria.location.provider import McpLocationProvider

    provider = MockLocationProvider()
    with pytest.raises(RiaValidationError):
        provider.district_traffic_baseline("", MONTH)
    with pytest.raises(RiaNotFoundError):
        provider.district_traffic_baseline("999999", MONTH)

    mcp_provider = McpLocationProvider(client=None, handshake=False)
    with pytest.raises(RiaValidationError):
        mcp_provider.district_traffic_baseline("abc", MONTH)


def test_caching_wrapper_exposes_district_baseline(monkeypatch, tmp_path):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    provider = get_provider("mock")
    baseline = provider.district_traffic_baseline("510104", MONTH)
    assert baseline["index"] > 0
    # 第二次命中缓存（mock 不记额度，仅验证包装可调用）
    again = provider.district_traffic_baseline("510104", MONTH)
    assert again["index"] == baseline["index"]


def test_capture_rate_reflects_competition_and_reach_adjustments(t2_snapshots):
    """回归：capture_rate 必须在乘完竞争/可达/客群修正后与最终日客流精确对齐。"""
    snap = copy.deepcopy(t2_snapshots["mall"])
    snap.daily_traffic = {"workday": 1000.0, "weekend": 1000.0, "holiday": 1000.0}
    ref = ReferenceStore(daily_customers=150.0, traffic_index=1000.0, store_name="同尺度参考店")
    est_ref = estimate(snap, _profile("mall"), reference_store=ref)
    assert est_ref.calibration == "reference_store"
    assert est_ref.capture_rate is not None
    # 竞争 × 可达 < 1，最终 capture_rate 必须等于 daily_customers / 1000（相对误差 < 1%）
    assert est_ref.capture_rate.base == pytest.approx(
        est_ref.daily_customers.base / 1000.0, rel=1e-2
    )
    assert est_ref.capture_rate.base < 0.15

    # 显式锚点路径同样一致
    est_anchor = estimate(
        snap,
        _profile("mall"),
        CostParams(extras={"revenue_model": {"anchor_traffic_index": 1000.0}}),
    )
    assert est_anchor.calibration == "category_benchmark"
    assert est_anchor.capture_rate is not None
    assert est_anchor.capture_rate.base == pytest.approx(
        est_anchor.daily_customers.base / 1000.0, rel=1e-2
    )


def test_peer_relative_heat_note_reports_distinct_ratio_and_heat_bounds(t2_snapshots):
    ests = estimate_batch([t2_snapshots["mall"], t2_snapshots["community"]], _profile("mall"))
    note = ests[0].relative_heat.note
    assert "0.25, 4.00" in note
    assert "0.55, 1.85" in note


def test_real_provider_skips_district_baseline_on_fence_site(monkeypatch, t2_snapshots):
    """真实模式对围栏点位跳过行政区查询（避免无效消耗 1 次 MCP 积分）。"""
    from ria.location.provider import BaseLocationProvider
    from ria.location.results import CapabilityResult

    class _FakeRealProvider(BaseLocationProvider):
        name = "mcp"
        is_mock = False

        def __init__(self):
            self.district_calls = 0

        def demographics_profile(self, site, month, **kw):
            return CapabilityResult(value={"uv_index": 1000.0}, sources=[], raw={}, warnings=[])

        def traffic_daily(self, site, month, **kw):
            return CapabilityResult(value={"uv_index": 1000.0}, sources=[], raw={}, warnings=[])

        def traffic_hourly(self, site, month, **kw):
            return CapabilityResult(value={"12": 100.0}, sources=[], raw={}, warnings=[])

        def competition(self, site, month, **kw):
            return CapabilityResult(value={"count": 5, "density_per_km2": 2.0}, sources=[], raw={}, warnings=[])

        def reach(self, site, **kw):
            return CapabilityResult(value={"minutes": 10, "area_km2": 1.0}, sources=[], raw={}, warnings=[])

        def district_traffic_baseline(self, adcode, month):
            self.district_calls += 1
            return {"index": 50000.0, "month": month, "adcode": adcode}

    monkeypatch.setenv("RIA_LOCATION_DISTRICT_BASELINE", "1")
    fake = _FakeRealProvider()
    snap = fake.fetch_snapshot(t2_snapshots["mall"].site, MONTH)
    assert fake.district_calls == 0
    assert "district_baseline" not in snap.extra
    assert any("避免无效消耗积分" in w for w in snap.warnings)
