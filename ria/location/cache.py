"""位置数据缓存与调用额度保护（JSON 文件存储，默认放 ``data/`` 下）。

设计要点（对应任务卡第 6 项与 ``docs/notes/T2.md`` 第 4 节）：

- **缓存键** = ``(provider, tool, 规范化参数, month)`` 的 sha256；同一站点 + 同一月份只取数一次；
- **TTL** 可配置（默认 30 天，环境变量 ``RIA_LOCATION_CACHE_TTL_HOURS``），过期自动失效；
- **手动失效**：``store.invalidate(provider=..., tool=..., month=...)`` / ``store.clear_entries()``；
- **调用计数与额度估算**：记录调用次数、已用积分（优先用底层返回的 ``chargeCnt``，否则按
  ``RIA_LOCATION_CREDIT_ESTIMATE`` 估算），超过 ``RIA_LOCATION_MAX_CALLS`` /
  ``RIA_LOCATION_MAX_CREDITS`` 时抛中文 ``RiaUnavailableError``；
- **缓存命中不再调用底层 provider**：由 :class:`CachingLocationProvider` 保证。

只读写本地 JSON 文件，不访问网络；测试可用 ``tmp_path`` 指定路径并注入假时钟。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from ria.contracts import RiaUnavailableError, SiteSnapshot, SiteSpec, now_iso
from ria.location.results import CapabilityResult

DEFAULT_TTL_HOURS = 30 * 24  # 月级数据 30 天足够；过期后重新取数
DEFAULT_MAX_CALLS = 60
DEFAULT_MAX_CREDITS = 3000.0  # 赛题提供 3000 积分
DEFAULT_CREDIT_ESTIMATE = 2.5  # 实测：围栏常驻分析(6 标签) 2.5 / 点位数量 0.5，保守取 2.5
STATE_VERSION = 1


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_cache_path() -> Path:
    """缓存文件路径：``RIA_LOCATION_CACHE_PATH``，缺省 ``<repo>/data/location_cache.json``。"""
    env_path = (os.getenv("RIA_LOCATION_CACHE_PATH") or "").strip()
    if env_path:
        return Path(env_path)
    return repo_root() / "data" / "location_cache.json"


def _env_float(name: str, default: Optional[float]) -> Optional[float]:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def canonical_params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """规范化参数：数值统一（1000 == 1000.0）、浮点保留 6 位、丢弃 None、键排序。"""
    out: dict[str, Any] = {}

    def _norm(value: Any) -> Any:
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, (int, float)):
            number = float(value)
            return int(number) if number.is_integer() else round(number, 6)
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, Mapping):
            return {str(k): _norm(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
        if isinstance(value, (list, tuple, set)):
            return [_norm(v) for v in value]
        return str(value)

    for key, value in (params or {}).items():
        normalized = _norm(value)
        if normalized is None or normalized == "":
            continue
        out[str(key)] = normalized
    return {k: out[k] for k in sorted(out)}


def cache_key(provider: str, tool: str, params: Mapping[str, Any] | None, month: Optional[str]) -> str:
    """``(provider, tool, 规范化参数, month)`` → sha256 十六进制键。"""
    payload = {
        "provider": str(provider),
        "tool": str(tool),
        "params": canonical_params(params),
        "month": str(month or ""),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def site_cache_params(site: SiteSpec) -> dict[str, Any]:
    """把站点几何与标识抽成缓存参数（改半径 / 改坐标即视为不同参数，会重新取数）。"""
    return canonical_params(
        {
            "site_id": site.id,
            "type": site.type,
            "aoi_id": site.aoi_id,
            "adcode": site.adcode,
            "wkt": site.wkt,
            "longitude": site.longitude,
            "latitude": site.latitude,
            "radius_m": site.radius_m,
        }
    )


class LocationStore:
    """JSON 缓存 + 调用计数 + 额度保护的存储层。"""

    def __init__(
        self,
        path: Optional[str | Path] = None,
        *,
        ttl_hours: Optional[float] = None,
        max_calls: Optional[float] = None,
        max_credits: Optional[float] = None,
        credit_estimate: Optional[float] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.path = Path(path) if path is not None else default_cache_path()
        resolved_ttl = ttl_hours if ttl_hours is not None else _env_float("RIA_LOCATION_CACHE_TTL_HOURS", DEFAULT_TTL_HOURS)
        self.ttl_seconds = float(resolved_ttl) * 3600.0
        resolved_calls = max_calls if max_calls is not None else _env_float("RIA_LOCATION_MAX_CALLS", DEFAULT_MAX_CALLS)
        self.max_calls = int(resolved_calls) if resolved_calls is not None else DEFAULT_MAX_CALLS
        resolved_credits = (
            max_credits if max_credits is not None else _env_float("RIA_LOCATION_MAX_CREDITS", DEFAULT_MAX_CREDITS)
        )
        self.max_credits = float(resolved_credits) if resolved_credits is not None else DEFAULT_MAX_CREDITS
        resolved_estimate = (
            credit_estimate
            if credit_estimate is not None
            else _env_float("RIA_LOCATION_CREDIT_ESTIMATE", DEFAULT_CREDIT_ESTIMATE)
        )
        self.credit_estimate = float(resolved_estimate) if resolved_estimate is not None else DEFAULT_CREDIT_ESTIMATE
        self._clock = clock or time.time
        self._state = self._load()
        self._dirty = False

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------

    def _fresh_state(self) -> dict[str, Any]:
        return {
            "version": STATE_VERSION,
            "entries": {},
            "quota": {
                "used_calls": 0,
                "used_credits": 0.0,
                "by_provider": {},
                "by_tool": {},
            },
            "stats": {"hits": 0, "misses": 0, "writes": 0, "invalidated": 0},
        }

    def _load(self) -> dict[str, Any]:
        state = self._fresh_state()
        if self.path.exists():
            try:
                with self.path.open("r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    state["entries"] = dict(loaded.get("entries") or {})
                    quota = dict(loaded.get("quota") or {})
                    state["quota"].update(quota)
                    stats = dict(loaded.get("stats") or {})
                    state["stats"].update(stats)
            except (OSError, ValueError):
                # 缓存损坏时按空缓存处理，不阻断主流程
                state = self._fresh_state()
        return state

    def save(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(self._state, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.path)
        self._dirty = False

    # ------------------------------------------------------------------
    # 缓存读写
    # ------------------------------------------------------------------

    @property
    def entries(self) -> dict[str, Any]:
        return self._state["entries"]

    def get(self, provider: str, tool: str, params: Mapping[str, Any] | None, month: Optional[str]) -> Optional[dict[str, Any]]:
        """命中返回缓存记录（含 ``data``）；过期或未命中返回 None。"""
        key = cache_key(provider, tool, params, month)
        entry = self.entries.get(key)
        if not entry:
            self._state["stats"]["misses"] += 1
            self._dirty = True
            return None
        expires_at = float(entry.get("expires_at", 0.0))
        if expires_at and expires_at <= self._clock():
            self.entries.pop(key, None)
            self._state["stats"]["misses"] += 1
            self._state["stats"]["invalidated"] += 1
            self._dirty = True
            return None
        self._state["stats"]["hits"] += 1
        self._dirty = True
        return entry

    def set(
        self,
        provider: str,
        tool: str,
        params: Mapping[str, Any] | None,
        month: Optional[str],
        data: Any,
    ) -> str:
        key = cache_key(provider, tool, params, month)
        now = self._clock()
        self.entries[key] = {
            "key": key,
            "provider": str(provider),
            "tool": str(tool),
            "params": canonical_params(params),
            "month": str(month or ""),
            "created_at": now_iso(),
            "created_ts": now,
            "expires_at": now + self.ttl_seconds,
            "data": data,
        }
        self._state["stats"]["writes"] += 1
        self._dirty = True
        return key

    def invalidate(
        self,
        *,
        provider: Optional[str] = None,
        tool: Optional[str] = None,
        month: Optional[str] = None,
    ) -> int:
        """按条件删除缓存条目（都不传 = 清空全部条目），返回删除数量。"""
        removed = 0
        for key, entry in list(self.entries.items()):
            if provider is not None and entry.get("provider") != provider:
                continue
            if tool is not None and entry.get("tool") != tool:
                continue
            if month is not None and str(entry.get("month") or "") != str(month):
                continue
            self.entries.pop(key, None)
            removed += 1
        if removed:
            self._state["stats"]["invalidated"] += removed
            self._dirty = True
        return removed

    def clear_entries(self) -> int:
        return self.invalidate()

    # ------------------------------------------------------------------
    # 调用计数 / 额度
    # ------------------------------------------------------------------

    def quota_status(self) -> dict[str, Any]:
        quota = self._state["quota"]
        used_calls = int(quota.get("used_calls", 0))
        used_credits = float(quota.get("used_credits", 0.0))
        remaining_calls = max(0, self.max_calls - used_calls)
        remaining_credits = max(0.0, self.max_credits - used_credits)
        est_calls_by_credits = int(remaining_credits // max(self.credit_estimate, 0.01))
        return {
            "used_calls": used_calls,
            "max_calls": self.max_calls,
            "remaining_calls": remaining_calls,
            "used_credits": round(used_credits, 4),
            "max_credits": self.max_credits,
            "remaining_credits": round(remaining_credits, 4),
            "credit_estimate_per_call": self.credit_estimate,
            "estimated_remaining_calls": min(remaining_calls, est_calls_by_credits),
            "by_provider": dict(quota.get("by_provider") or {}),
            "by_tool": dict(quota.get("by_tool") or {}),
            "cache": dict(self._state["stats"]),
            "entries": len(self.entries),
        }

    def check_quota(self, tool: str = "") -> None:
        """调用前检查额度；触发保护时抛中文 ``RiaUnavailableError``。"""
        status = self.quota_status()
        if status["used_calls"] + 1 > status["max_calls"]:
            raise RiaUnavailableError(
                "位置数据调用额度保护已触发：本次允许的最大调用次数为 "
                f"{status['max_calls']} 次，已使用 {status['used_calls']} 次"
                f"{f'（即将调用 {tool}）' if tool else ''}。"
                "请改用 mock 模式（LOCATION_PROVIDER=mock）、提高 RIA_LOCATION_MAX_CALLS，"
                "或清理/复用缓存后重试。"
            )
        if status["used_credits"] + self.credit_estimate > status["max_credits"]:
            raise RiaUnavailableError(
                "位置数据积分额度保护已触发：可用积分上限 "
                f"{status['max_credits']}，已估算使用 {status['used_credits']}，"
                f"下一次调用预计消耗 {self.credit_estimate} 积分。"
                "请改用 mock 模式（LOCATION_PROVIDER=mock）或提高 RIA_LOCATION_MAX_CREDITS 后重试。"
            )

    def record_call(self, provider: str, tool: str, credits: Optional[float] = None) -> dict[str, Any]:
        """记录一次真实调用（次数 + 积分）。``credits`` 为空时按估算值累计。"""
        quota = self._state["quota"]
        cost = self.credit_estimate if credits is None else float(credits)
        quota["used_calls"] = int(quota.get("used_calls", 0)) + 1
        quota["used_credits"] = round(float(quota.get("used_credits", 0.0)) + cost, 4)
        by_provider = dict(quota.get("by_provider") or {})
        entry = dict(by_provider.get(provider) or {"calls": 0, "credits": 0.0})
        entry["calls"] = int(entry.get("calls", 0)) + 1
        entry["credits"] = round(float(entry.get("credits", 0.0)) + cost, 4)
        by_provider[provider] = entry
        quota["by_provider"] = by_provider
        by_tool = dict(quota.get("by_tool") or {})
        tool_entry = dict(by_tool.get(tool) or {"calls": 0, "credits": 0.0})
        tool_entry["calls"] = int(tool_entry.get("calls", 0)) + 1
        tool_entry["credits"] = round(float(tool_entry.get("credits", 0.0)) + cost, 4)
        by_tool[tool] = tool_entry
        quota["by_tool"] = by_tool
        self._dirty = True
        return self.quota_status()

    def reset_quota(self) -> None:
        self._state["quota"] = self._fresh_state()["quota"]
        self._dirty = True


# ---------------------------------------------------------------------------
# 带缓存与额度保护 Provider 包装
# ---------------------------------------------------------------------------


class CachingLocationProvider:
    """给任意 ``LocationProvider`` 套上缓存 + 额度保护（协议保持不变）。

    - 缓存命中直接返回，不调用底层 provider；
    - 缓存未命中先做额度检查（mock provider 不消耗额度），调用后记录次数与积分；
    - 读接口与 ``fetch_snapshot`` 都走同一套 ``(provider, tool, 规范化参数, month)`` 键。
    """

    def __init__(self, inner: Any, store: Optional[LocationStore] = None, *, cache_enabled: bool = True) -> None:
        self.inner = inner
        self.store = store if store is not None else LocationStore()
        self.cache_enabled = cache_enabled
        self.name = getattr(inner, "name", "unknown")
        self.is_mock = bool(getattr(inner, "is_mock", False))

    # ---- 编解码 ----
    def _encode(self, tool: str, result: Any) -> Any:
        if tool == "fetch_snapshot":
            return result.to_dict() if isinstance(result, SiteSnapshot) else result
        if tool == "resolve_sites":
            return [s.to_dict() if isinstance(s, SiteSpec) else s for s in result]
        if isinstance(result, CapabilityResult):
            return result.to_dict()
        return result

    def _decode(self, tool: str, data: Any) -> Any:
        if tool == "fetch_snapshot":
            return SiteSnapshot.from_dict(data)
        if tool == "resolve_sites":
            return [SiteSpec.from_dict(item) for item in (data or [])]
        if tool in (
            "demographics_profile",
            "traffic_daily",
            "traffic_hourly",
            "competition",
            "reach",
        ):
            return CapabilityResult.from_dict(data)
        return data

    # ---- 通用调用路径 ----
    def _invoke(self, tool: str, params: Mapping[str, Any], month: Optional[str], call: Callable[[], Any]) -> Any:
        if not self.cache_enabled:
            return self._guarded_call(tool, call)
        cached = self.store.get(self.name, tool, params, month)
        if cached is not None:
            return self._decode(tool, cached.get("data"))
        result = self._guarded_call(tool, call)
        self.store.set(self.name, tool, params, month, self._encode(tool, result))
        self.store.save()
        return result

    def _guarded_call(self, tool: str, call: Callable[[], Any]) -> Any:
        if self.is_mock:
            return call()
        self.store.check_quota(tool)
        charge: Optional[float] = None
        try:
            result = call()
            if isinstance(result, CapabilityResult):
                charge = result.charge_cnt
            else:
                charge = getattr(self.inner, "last_charge_cnt", None)
            return result
        finally:
            if charge is None:
                # 失败路径 / 非 CapabilityResult 路径：取底层本次公开方法累计的 chargeCnt；
                # 仍为 None 时由 record_call 按估算值计（不把「未返回 chargeCnt」当成 0.0）
                charge = getattr(self.inner, "last_charge_cnt", None)
            self.store.record_call(self.name, tool, credits=charge)
            self.store.save()

    # ---- LocationProvider 协议 ----
    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        params = {"query": (query or "").strip(), "city": (city or "").strip()}
        return self._invoke("resolve_sites", params, None, lambda: self.inner.resolve_sites(query, city))

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        params = site_cache_params(site)
        modes_fn = getattr(self.inner, "snapshot_reach_modes", None)
        if callable(modes_fn):
            modes = tuple(modes_fn())
            if modes and modes != ("walk",):
                params["reach_modes"] = list(modes)
        return self._invoke("fetch_snapshot", params, month, lambda: self.inner.fetch_snapshot(site, month))

    # ---- 3 组能力（可选直接调用，同样走缓存）----
    def demographics_profile(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        params = {**site_cache_params(site), **canonical_params(kwargs)}
        return self._invoke(
            "demographics_profile", params, month, lambda: self.inner.demographics_profile(site, month, **kwargs)
        )

    def traffic_daily(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        params = {**site_cache_params(site), **canonical_params(kwargs)}
        return self._invoke("traffic_daily", params, month, lambda: self.inner.traffic_daily(site, month, **kwargs))

    def traffic_hourly(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        params = {**site_cache_params(site), **canonical_params(kwargs)}
        return self._invoke("traffic_hourly", params, month, lambda: self.inner.traffic_hourly(site, month, **kwargs))

    def competition(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        params = {**site_cache_params(site), **canonical_params(kwargs)}
        return self._invoke("competition", params, month, lambda: self.inner.competition(site, month, **kwargs))

    def reach(self, site: SiteSpec, **kwargs: Any) -> CapabilityResult:
        params = {**site_cache_params(site), **canonical_params(kwargs)}
        return self._invoke("reach", params, None, lambda: self.inner.reach(site, **kwargs))

    def district_traffic_baseline(self, adcode: str, month: str) -> Any:
        """P0-1 可选增强：同行政区月级客流基准（走缓存 + 额度保护，按 (adcode, month) 缓存）。"""
        params = {"adcode": str(adcode or "").strip()}
        return self._invoke(
            "district_traffic_baseline",
            params,
            month,
            lambda: self.inner.district_traffic_baseline(adcode, month),
        )
