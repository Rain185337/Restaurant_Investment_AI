"""可选取数脚本：用真实云睿 MCP 记录一份快照夹具（**默认不联网**）。

只有显式设置 ``RIA_REAL_MCP=1`` 才会发起真实调用；每次调用都会消耗 MCP 积分并计入
``data/location_cache.json`` 的额度计数（见 ``ria.location.cache.LocationStore``）。

用法::

    # 1) 查看内置示例候选点（不联网）
    .venv/bin/python scripts/record_fixtures.py --list

    # 2) 真实取一份快照（会计积分，务必先用额度估算确认）
    RIA_REAL_MCP=1 .venv/bin/python scripts/record_fixtures.py \
        --site mock-mall-chunxi --month 202609 \
        --out ria/location/fixtures/recorded_mall_202609.json

    # 3) 用真实地名解析候选点（会调用 amap_v3_place_text）
    RIA_REAL_MCP=1 .venv/bin/python scripts/record_fixtures.py \
        --query "成都春熙路" --city 成都 --month 202609 --dry-run

脚本行为：
- 默认 ``LOCATION_PROVIDER=mcp`` + ``RIA_REAL_MCP=1`` 才会真正调用；
- ``--dry-run`` 只打印将要调用的工具与参数，不联网；
- 写出的文件包含 ``provenance.note = "真实 MCP 取数"`` 与调用统计，**不含任何 token / URL**；
- 单次运行最多 12 次工具调用（可用 ``--max-calls`` 调小），超过即中止。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ria.contracts import SiteSpec  # noqa: E402
from ria.location import fixtures as fixture_loader  # noqa: E402
from ria.location.cache import CachingLocationProvider, LocationStore  # noqa: E402
from ria.location.provider import McpLocationProvider, MockLocationProvider  # noqa: E402

DEFAULT_MAX_CALLS = 12
REAL_MCP_ENV = "RIA_REAL_MCP"


def _real_mcp_enabled() -> bool:
    return (os.getenv(REAL_MCP_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def _credentials_configured() -> bool:
    """只判断是否已配置 MCP 凭证（env 或本地 .env），不读取 / 不打印任何值。"""
    from ria.location.mcp_client import _resolve_credential

    return bool(_resolve_credential("AMAP_MCP_URL", None) and _resolve_credential("AMAP_MCP_TOKEN", None))


def _site_from_id(site_id: str) -> SiteSpec:
    for fx in fixture_loader.load_all_fixtures():
        site = fx.get("site") or {}
        if site.get("id") == site_id:
            spec = SiteSpec.from_dict(site)
            spec.is_mock = False  # 用真实取数时，点位定义不再是示例数据
            spec.source = None
            return spec
    raise SystemExit(f"未知的示例点 id：{site_id!r}（可用 --list 查看）")


def _print_list() -> None:
    provider = MockLocationProvider()
    print("内置示例候选点（仅用于取数轮廓 / 离线演示，非真实门店）：")
    for spec in provider.candidate_sites():
        print(f"  - {spec.id} | {spec.name} | type={spec.type} | {spec.longitude},{spec.latitude} | 半径 {spec.radius_m} m")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="记录真实云睿 MCP 快照夹具（默认不联网）")
    parser.add_argument("--list", action="store_true", help="列出内置示例候选点（不联网）")
    parser.add_argument("--site", default=None, help="内置示例候选点 id（如 mock-mall-chunxi）")
    parser.add_argument("--query", default=None, help="用真实地名解析候选点（调用 amap_v3_place_text）")
    parser.add_argument("--city", default=None, help="配合 --query 的城市限定")
    parser.add_argument("--month", default=None, help="统计月份 YYYYMM（缺省 RIA_DATA_MONTH 或 202609）")
    parser.add_argument("--out", default=None, help="输出 JSON 路径（缺省 ria/location/fixtures/recorded_<site>_<month>.json）")
    parser.add_argument("--dry-run", action="store_true", help="只打印调用计划，不联网")
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS, help=f"本次允许的最大工具调用数（默认 {DEFAULT_MAX_CALLS}）")
    args = parser.parse_args(argv)

    if args.list:
        _print_list()
        return 0

    if not args.site and not args.query:
        parser.error("请提供 --site（内置示例点）或 --query（真实地名），或使用 --list")

    month = args.month or os.getenv("RIA_DATA_MONTH") or "202609"
    site = _site_from_id(args.site) if args.site else None

    if args.dry_run:
        print("【dry-run】不会发起任何网络请求。")
        print("  统计月份：", month)
        print("  端点凭证：", "已配置（值不打印）" if _credentials_configured() else "未配置（.env 需提供）")
        if site is not None:
            print("  点位：", site.id, site.name, f"({site.longitude},{site.latitude}) 半径 {site.radius_m} m")
            print("  预计工具调用：常驻分析/围栏、客流天级×3、客流小时级、点位数量、步行可达圈（约 6 次，具体积分以返回 chargeCnt 为准）")
        if args.query:
            print("  候选点解析：amap_v3_place_text keywords=", args.query, "city=", args.city)
        return 0

    if not _real_mcp_enabled():
        raise SystemExit(
            f"拒绝联网：真实取数需要显式设置 {REAL_MCP_ENV}=1（本例未发起任何请求）。"
            "先用 --dry-run 查看调用计划。"
        )

    store = LocationStore()
    store.max_calls = min(store.max_calls, int(args.max_calls))
    inner = McpLocationProvider()
    provider = CachingLocationProvider(inner, store)

    if site is None:
        candidates = provider.resolve_sites(args.query, city=args.city)
        site = candidates[0]
        print(f"候选点解析：{len(candidates)} 个，采用第一个：{site.name}（{site.longitude},{site.latitude}）")

    snapshot = provider.fetch_snapshot(site, month)
    out_path = (
        Path(args.out)
        if args.out
        else REPO_ROOT / "ria" / "location" / "fixtures" / f"recorded_{site.id}_{month}.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "fixture_id": f"recorded_{site.id}",
        "label": f"真实 MCP 取数快照（{site.name} · {month}）",
        "is_mock": False,
        "fixture_month": month,
        "provenance": {
            "summary": "真实云睿 MCP 取数（会计积分）；不是 mock 数据",
            "note": "真实 MCP 取数",
        },
        "snapshot": snapshot.to_dict(),
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已写入：", out_path)
    print("工具调用次数：", inner._client.tool_call_count, "· 额度状态：", json.dumps(store.quota_status(), ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover - 手工脚本入口
    sys.exit(main())
