"""pytest 全局配置（T0 初版；T9 可补充，但不得破坏离线默认）。

默认离线：
- LOCATION_PROVIDER=mock（不访问真实 MCP）
- RIA_LLM_PROVIDER=none（只用规则抽取，不调用 LLM）
- RIA_DATA_MONTH=202609（mock 数据统计月份）

真实 MCP / LLM 冒烟必须由显式环境变量开启并放在单独脚本中（不计入默认测试）。
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("LOCATION_PROVIDER", "mock")
os.environ.setdefault("RIA_LLM_PROVIDER", "none")
os.environ.setdefault("RIA_DATA_MONTH", "202609")

# 测试缓存隔离（Lead，G3 前修复）：默认把位置缓存写到临时目录，避免污染仓库 data/
import tempfile as _tempfile  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

os.environ.setdefault(
    "RIA_LOCATION_CACHE_PATH",
    str(_Path(_tempfile.mkdtemp(prefix="ria-test-cache-")) / "location_cache.json"),
)

from tests.fixtures.samples import (  # noqa: E402
    sample_calc_result,
    sample_calc_result_community,
    sample_comparison_result,
    sample_cost_params,
    sample_plan_version,
    sample_revenue_estimate,
    sample_report_data,
    sample_snapshot_community,
    sample_snapshot_mall,
    sample_user_profile,
)


@pytest.fixture
def sample_snapshot():
    """商场店 mock SiteSnapshot（T0 最小样例）。"""
    return sample_snapshot_mall()


@pytest.fixture
def sample_snapshot_mall_fixture():
    return sample_snapshot_mall()


@pytest.fixture
def sample_snapshot_community_fixture():
    return sample_snapshot_community()


@pytest.fixture
def sample_revenue():
    return sample_revenue_estimate()


@pytest.fixture
def sample_calc():
    return sample_calc_result()


@pytest.fixture
def sample_calc_community():
    return sample_calc_result_community()


@pytest.fixture
def sample_profile():
    return sample_user_profile()


@pytest.fixture
def sample_params():
    return sample_cost_params()


@pytest.fixture
def sample_version():
    return sample_plan_version()


@pytest.fixture
def sample_comparison():
    return sample_comparison_result()


@pytest.fixture
def sample_report():
    return sample_report_data()
