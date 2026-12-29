"""云睿 MCP（高德云图）JSON-RPC 客户端（Streamable HTTP，stateless）。

2026-12-29 只读探测确认的协议事实（详见 ``docs/notes/T2.md`` 第 1 节）：
- 端点来自 ``AMAP_MCP_URL``，鉴权为请求头 ``Authorization: Bearer <AMAP_MCP_TOKEN>``；
- 单次 POST JSON-RPC 2.0 即可：``initialize`` → ``result.serverInfo.name = cloudmap-gateway-mcp``，
  服务端返回 ``protocolVersion = 2025-03-26``，**不下发 Mcp-Session-Id**（无状态）；
- ``tools/list`` 返回 24 个工具；``tools/call`` 的结果在 ``result.content[0].text``（一段 JSON 字符串）；
- 业务载荷形如 ``{"code":0,"message":"请求成功","data":{"chargeCnt":2.5, ...}}``，
  ``data.chargeCnt`` 为该次调用计费积分。

安全约定：
- 本模块**不打印、不记录、不返回** token 与带凭证 URL；错误消息里若出现 token 会被替换为 ``***``；
- 所有异常都转成中文 ``RiaUnavailableError``（网络不可用 / 鉴权失败 / 协议异常 / 工具报错）；
- 测试通过注入 ``transport`` 完全离线，不访问网络。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from ria.contracts import RiaUnavailableError, now_iso

try:  # requests 已在 requirements.txt
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

PROTOCOL_VERSION = "2025-03-26"
CLIENT_INFO = {"name": "ria-location-client", "version": "0.2.0"}

#: 本地 .env 路径（仅用于在环境变量缺失时取凭证，绝不打印 / 不写入任何产出）
DOTENV_PATH = Path(__file__).resolve().parents[2] / ".env"

#: transport(payload: dict) -> 已解析的 JSON-RPC 响应 dict；抛 RiaUnavailableError 表示传输层失败
Transport = Callable[[dict[str, Any]], dict[str, Any]]


def _dotenv_value(name: str) -> str:
    """读取本地 .env 中某项（仅取环境变量未设置时的兜底；不打印、不落盘）。"""
    path = DOTENV_PATH
    if not path.exists():
        return ""
    try:
        from dotenv import dotenv_values  # python-dotenv 已在 requirements.txt

        return str(dotenv_values(path).get(name) or "").strip().strip('"').strip("'")
    except Exception:  # pragma: no cover - 缺依赖时手工解析
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
        return ""


def _resolve_credential(name: str, explicit: Optional[str]) -> str:
    """凭证解析顺序：显式参数 > 环境变量 > 本地 .env；显式传空串表示「明确不使用」。"""
    if explicit is not None:
        return str(explicit).strip().strip('"').strip("'")
    env_value = (os.getenv(name) or "").strip()
    if env_value:
        return env_value.strip('"').strip("'")
    return _dotenv_value(name)


def _redact(text: Any, token: str) -> str:
    out = "" if text is None else str(text)
    if token:
        out = out.replace(token, "***")
    return out


def parse_sse_body(body: str) -> dict[str, Any]:
    """从 ``text/event-stream`` 文本里取最后一条 ``data:`` 的 JSON。"""
    last: Optional[dict[str, Any]] = None
    for line in (body or "").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        chunk = line[len("data:") :].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            parsed = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            last = parsed
    if last is None:
        raise RiaUnavailableError("云睿 MCP 返回了无法解析的事件流内容")
    return last


def parse_tool_result(result: Mapping[str, Any], *, token: str = "", tool: str = "") -> dict[str, Any]:
    """解析 ``tools/call`` 的 ``result``：取 ``content[].text`` 里的 JSON 载荷。"""
    if not isinstance(result, Mapping):
        raise RiaUnavailableError(f"云睿 MCP 工具 {tool or ''} 返回结构异常（缺少 result）".strip())
    if result.get("isError"):
        message = _extract_text(result) or "未知错误"
        raise RiaUnavailableError(
            _redact(f"云睿 MCP 工具 {tool} 返回错误：{message}", token)
        )
    structured = result.get("structuredContent")
    if isinstance(structured, Mapping) and structured:
        return dict(structured)
    text = _extract_text(result)
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except ValueError:
        return {"text": _redact(text, token)}
    if isinstance(parsed, Mapping):
        return dict(parsed)
    return {"value": parsed}


def _extract_text(result: Mapping[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, Mapping) and item.get("type") == "text" and item.get("text"):
                return str(item["text"])
    if isinstance(content, str):
        return content
    return ""


class McpClient:
    """最小云睿 MCP 客户端：``initialize`` / ``list_tools`` / ``call_tool``。"""

    def __init__(
        self,
        url: Optional[str] = None,
        token: Optional[str] = None,
        *,
        timeout: float = 30.0,
        transport: Optional[Transport] = None,
        max_retries: int = 1,
        handshake: bool = True,
    ) -> None:
        self._url = _resolve_credential("AMAP_MCP_URL", url)
        self._token = _resolve_credential("AMAP_MCP_TOKEN", token)
        self.timeout = float(timeout)
        self._transport = transport
        self.max_retries = max(0, int(max_retries))
        self.handshake = handshake
        self._id = 0
        self._initialized = False
        self._session_id: Optional[str] = None
        self.server_info: dict[str, Any] = {}
        self.protocol_version: str = ""
        self.call_count = 0  # 真实 HTTP 往返次数（含 initialize / tools/list）
        self.tool_call_count = 0  # 仅 tools/call 次数
        self.last_retrieved_at: Optional[str] = None
        self.last_request_meta: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # 配置与传输
    # ------------------------------------------------------------------

    @property
    def is_configured(self) -> bool:
        return bool(self._url and self._token)

    @property
    def is_offline_transport(self) -> bool:
        """是否注入了离线 transport（测试用）；为 True 时不会走真实网络。"""
        return self._transport is not None

    def _require_credentials(self) -> None:
        if not self._url or not self._token:
            raise RiaUnavailableError(
                "未配置云睿 MCP 凭证（AMAP_MCP_URL / AMAP_MCP_TOKEN），无法调用真实位置数据。"
                "请改用 mock 模式（LOCATION_PROVIDER=mock），或在 .env 中补齐凭证后重试。"
            )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self._token}",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _http_transport(self, payload: dict[str, Any]) -> dict[str, Any]:
        if requests is None:  # pragma: no cover
            raise RiaUnavailableError("缺少 requests 依赖，无法调用云睿 MCP；请改用 mock 模式")
        try:
            response = requests.post(
                self._url, json=payload, headers=self._headers(), timeout=self.timeout
            )
        except requests.Timeout as exc:  # type: ignore[union-attr]
            raise RiaUnavailableError(
                f"云睿 MCP 请求超时（>{self.timeout:.0f} 秒），请稍后重试或改用 mock 模式"
            ) from exc
        except requests.RequestException as exc:  # type: ignore[union-attr]
            raise RiaUnavailableError(
                f"云睿 MCP 网络不可用：{type(exc).__name__}；请检查网络或改用 mock 模式"
            ) from exc

        session_id = response.headers.get("Mcp-Session-Id")
        if session_id:
            self._session_id = session_id

        status = response.status_code
        if status in (401, 403):
            raise RiaUnavailableError(
                f"云睿 MCP 鉴权失败（HTTP {status}）：请检查 .env 中的 AMAP_MCP_TOKEN 是否有效或已过期；"
                "可改用 mock 模式（LOCATION_PROVIDER=mock）继续演示"
            )
        if status == 404:
            raise RiaUnavailableError(
                "云睿 MCP 接口地址不存在（HTTP 404）：请检查 .env 中的 AMAP_MCP_URL"
            )
        if status >= 400:
            raise RiaUnavailableError(
                _redact(f"云睿 MCP 返回异常状态码 HTTP {status}；请稍后重试或改用 mock 模式", self._token)
            )
        content_type = (response.headers.get("Content-Type") or "").lower()
        if "text/event-stream" in content_type:
            return parse_sse_body(response.text)
        try:
            parsed = response.json()
        except ValueError as exc:
            raise RiaUnavailableError("云睿 MCP 返回了非 JSON 响应，协议不匹配；请改用 mock 模式") from exc
        if not isinstance(parsed, dict):
            raise RiaUnavailableError("云睿 MCP 返回了非对象 JSON 响应，协议不匹配")
        return parsed

    def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        transport = self._transport or self._http_transport
        self.call_count += 1
        return transport(payload)

    def _rpc(self, method: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            payload["params"] = dict(params)

        last_error: Optional[BaseException] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._send(payload)
                break
            except RiaUnavailableError as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    raise
            except Exception as exc:  # pragma: no cover - 传输层意外异常
                last_error = RiaUnavailableError(
                    f"云睿 MCP 调用异常：{type(exc).__name__}"
                )
                if attempt >= self.max_retries:
                    raise last_error from exc
        else:  # pragma: no cover - 循环必然 break/raise
            raise last_error or RiaUnavailableError("云睿 MCP 调用失败")

        if not isinstance(response, dict):
            raise RiaUnavailableError("云睿 MCP 响应不是 JSON-RPC 对象")
        error = response.get("error")
        if isinstance(error, Mapping):
            message = _redact(error.get("message") or error, self._token)
            raise RiaUnavailableError(
                f"云睿 MCP 协议错误（{method}）：{message}（code={error.get('code')}）"
            )
        result = response.get("result")
        if not isinstance(result, Mapping):
            raise RiaUnavailableError(f"云睿 MCP 响应缺少 result（{method}）")
        return dict(result)

    # ------------------------------------------------------------------
    # 协议方法
    # ------------------------------------------------------------------

    def initialize(self) -> dict[str, Any]:
        """MCP 握手（幂等，只做一次）；返回 ``serverInfo``。"""
        if self._initialized:
            return self.server_info
        self._require_credentials()
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": dict(CLIENT_INFO),
            },
        )
        self.server_info = dict(result.get("serverInfo") or {})
        self.protocol_version = str(result.get("protocolVersion") or "")
        self._initialized = True
        return self.server_info

    def list_tools(self) -> list[dict[str, Any]]:
        """返回服务端工具清单（只读，不计积分）。"""
        self._require_credentials()
        result = self._rpc("tools/list", {})
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise RiaUnavailableError("云睿 MCP tools/list 返回结构异常（缺少 tools 数组）")
        return [dict(t) for t in tools if isinstance(t, Mapping)]

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """调用一个工具，返回解析后的业务载荷（dict）。"""
        self._require_credentials()
        if self.handshake and not self._initialized:
            self.initialize()
        self.tool_call_count += 1
        self.last_request_meta = {"tool": name, "arguments": dict(arguments or {})}
        result = self._rpc("tools/call", {"name": name, "arguments": dict(arguments or {})})
        self.last_retrieved_at = now_iso()
        payload = parse_tool_result(result, token=self._token, tool=name)
        if isinstance(payload, Mapping) and payload.get("code") not in (None, 0, "0", 200, "200"):
            # 业务层错误（非 JSON-RPC 错误）：转成中文异常，消息里脱敏
            message = _redact(payload.get("message") or payload.get("detail") or "", self._token)
            raise RiaUnavailableError(
                f"云睿 MCP 工具 {name} 返回业务错误（code={payload.get('code')}）：{message or '无错误说明'}"
            )
        return payload
