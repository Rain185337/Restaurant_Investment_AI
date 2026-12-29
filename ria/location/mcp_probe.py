"""云睿 MCP 只读探测脚本（**仅显式开关下执行**，默认拒绝联网）。

用法::

    RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe                 # 仅 initialize + tools/list（不计积分）
    RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe --write-registry # 同时重写 tool_registry.json
    RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe --smoke amap_gapi_poi_query_category_brand_cnt \
        --arguments '{"type":"circle","typeInfo":"104.0817,30.6570,1","brandOrCategory":"category","code":"050300","ds":"202609"}'

安全与限额：
- 未设置 ``RIA_REAL_MCP=1`` 时直接退出（不发起任何网络请求）；
- 单次运行最多 ``MAX_REQUESTS = 5`` 次 HTTP 往返（含 initialize / tools/list），超出即中止；
- 只做只读操作（``initialize`` / ``tools/list`` / 指定工具的只读 ``tools/call``）；
- 不打印 token、不打印带凭证的 URL、不打印请求头；
- 本脚本不进入 pytest 收集范围（文件名不以 ``test_`` 开头，且 pytest ``testpaths=["tests"]``）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from ria.location.mcp_client import McpClient
from ria.location.registry import DEFAULT_REGISTRY_PATH, build_registry, load_registry

REAL_MCP_ENV = "RIA_REAL_MCP"
MAX_REQUESTS = 5


def _gate_enabled() -> bool:
    import os

    return (os.getenv(REAL_MCP_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def probe(*, write_registry: bool = False, smoke_tool: Optional[str] = None, smoke_arguments: Optional[str] = None) -> dict[str, Any]:
    """执行只读探测；返回摘要（不含任何凭证）。"""
    if not _gate_enabled():
        raise SystemExit(
            f"拒绝联网：请显式设置环境变量 {REAL_MCP_ENV}=1 后再运行探测脚本（本例未发起任何请求）。"
        )
    client = McpClient(handshake=True)
    summary: dict[str, Any] = {"requests": [], "registry_written": None, "smoke": None}

    server_info = client.initialize()
    summary["requests"].append("initialize")
    summary["server_info"] = server_info
    summary["protocol_version"] = client.protocol_version

    tools = client.list_tools()
    summary["requests"].append(f"tools/list（{len(tools)} 个工具）")
    summary["tool_count"] = len(tools)

    if write_registry:
        registry = build_registry(tools)
        DEFAULT_REGISTRY_PATH.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        summary["registry_written"] = str(DEFAULT_REGISTRY_PATH)

    if smoke_tool:
        if client.call_count + 1 > MAX_REQUESTS:
            raise SystemExit(f"已达到单次运行请求上限（{MAX_REQUESTS} 次），中止工具冒烟调用")
        arguments = json.loads(smoke_arguments or "{}")
        payload = client.call_tool(smoke_tool, arguments)
        summary["requests"].append(f"tools/call {smoke_tool}")
        summary["smoke"] = {"tool": smoke_tool, "payload_keys": sorted(payload.keys())}

    if client.call_count > MAX_REQUESTS:
        raise SystemExit(f"请求次数超过上限（{MAX_REQUESTS} 次）：{client.call_count}")
    summary["http_requests"] = client.call_count
    summary["tool_calls"] = client.tool_call_count
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="云睿 MCP 只读探测（需 RIA_REAL_MCP=1）")
    parser.add_argument("--write-registry", action="store_true", help="把 tools/list 结果写入 ria/location/tool_registry.json")
    parser.add_argument("--smoke", default=None, help="只读冒烟调用的工具名（会计积分，默认不调用）")
    parser.add_argument("--arguments", default="{}", help="--smoke 的 JSON 参数")
    parser.add_argument("--show-registry", action="store_true", help="只打印本地 tool_registry.json 摘要（不联网）")
    args = parser.parse_args(argv)

    if args.show_registry:
        registry = load_registry()
        meta = registry.get("meta", {})
        print("tool_registry.json：工具数", meta.get("tool_count"), "· MVP 能力", meta.get("mvp_capabilities"))
        return 0

    summary = probe(write_registry=args.write_registry, smoke_tool=args.smoke, smoke_arguments=args.arguments)
    print("云睿 MCP 只读探测完成：")
    print("  服务端：", summary.get("server_info"), "协议：", summary.get("protocol_version"))
    print("  请求次数：", summary.get("http_requests"), "（tool_call:", summary.get("tool_calls"), "）")
    for item in summary.get("requests", []):
        print("   -", item)
    if summary.get("registry_written"):
        print("  已写入：", Path(summary["registry_written"]).name)
    if summary.get("smoke"):
        print("  冒烟结果：", summary["smoke"])
    return 0


if __name__ == "__main__":  # pragma: no cover - 手工脚本入口
    sys.exit(main())
