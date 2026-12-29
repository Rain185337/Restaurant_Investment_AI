"""分类 / 品牌代码字典（读 ``config/location_codes.yaml``）。

职责：
- 中文品类名 / 别名 → 高德 POI 行业分类代码（只收敛 ``config`` 中已标注来源的条目）；
- 允许用户手工输入代码，并按格式校验（分类 2–6 位数字、品牌大写字母或数字，最多 10 个）；
- 字典里查不到时给出中文可读提示（列出可用别名），不做任何猜测。

本模块只读本地 YAML，不访问网络。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from ria.contracts import RiaValidationError
from ria.location.validation import validate_brand_code, validate_category_code, validate_codes

try:  # PyYAML 已在 requirements.txt；缺失时给出中文提示
    import yaml
except ImportError:  # pragma: no cover - 环境缺依赖时的兜底
    yaml = None  # type: ignore[assignment]

DEFAULT_DICTIONARY_PATH = Path(__file__).resolve().parents[2] / "config" / "location_codes.yaml"

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def dictionary_path(path: Optional[str | Path] = None) -> Path:
    return Path(path) if path is not None else DEFAULT_DICTIONARY_PATH


def load_code_dictionary(path: Optional[str | Path] = None) -> dict[str, Any]:
    """读取代码字典（按文件 mtime 缓存，文件变更后自动重载）。"""
    resolved = dictionary_path(path)
    if not resolved.exists():
        raise RiaValidationError(f"未找到分类代码字典文件：{resolved}")
    if yaml is None:  # pragma: no cover
        raise RiaValidationError("缺少 PyYAML 依赖，无法读取分类代码字典（config/location_codes.yaml）")
    key = str(resolved.resolve())
    mtime = resolved.stat().st_mtime
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    with resolved.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise RiaValidationError(f"分类代码字典格式非法（应为 YAML 映射）：{resolved}")
    data.setdefault("categories", [])
    data.setdefault("brands", [])
    _CACHE[key] = (mtime, data)
    return data


def clear_dictionary_cache() -> None:
    """清空字典缓存（测试用）。"""
    _CACHE.clear()


def list_categories(path: Optional[str | Path] = None) -> list[dict[str, Any]]:
    return list(load_code_dictionary(path).get("categories", []) or [])


def list_brands(path: Optional[str | Path] = None) -> list[dict[str, Any]]:
    return list(load_code_dictionary(path).get("brands", []) or [])


def _entries(kind: str, path: Optional[str | Path]) -> list[dict[str, Any]]:
    if kind == "category":
        return list_categories(path)
    if kind == "brand":
        return list_brands(path)
    raise RiaValidationError(f"代码类型非法：{kind!r}（可选 category / brand）")


def describe_code(code: str, *, kind: str = "category", path: Optional[str | Path] = None) -> Optional[dict[str, Any]]:
    """按代码查字典条目；查不到返回 ``None``（手工输入的合法代码可能不在字典里）。"""
    target = str(code).strip()
    for entry in _entries(kind, path):
        if str(entry.get("code", "")).strip() == target:
            return dict(entry)
    return None


def available_names(kind: str = "category", path: Optional[str | Path] = None, limit: int = 12) -> list[str]:
    """字典中可用的中文名（用于错误提示 / UI 下拉）。"""
    names: list[str] = []
    for entry in _entries(kind, path):
        name = str(entry.get("name", "")).strip()
        if name:
            names.append(name)
    return names[:limit]


def available_aliases(kind: str = "category", path: Optional[str | Path] = None, limit: int = 20) -> list[str]:
    """字典中可用的中文别名（错误提示用：每个条目取最多 2 个别名，保证覆盖各品类）。"""
    aliases: list[str] = []
    for entry in _entries(kind, path):
        taken = 0
        for alias in entry.get("aliases") or []:
            text = str(alias).strip()
            if not text or text in aliases:
                continue
            aliases.append(text)
            taken += 1
            if len(aliases) >= limit or taken >= 2:
                break
        if len(aliases) >= limit:
            break
    return aliases


def resolve_code(name_or_code: Any, *, kind: str = "category", path: Optional[str | Path] = None) -> str:
    """把「中文品类/品牌名或手工代码」解析为合法代码。

    - 输入是纯数字（分类）或大写字母数字（品牌）→ 直接按手工代码校验并返回；
    - 输入命中字典中文名 / 别名 → 返回字典条目代码；
    - 命中不到 → 抛中文 ``RiaValidationError``（列出可用名称与「可手工输入代码」提示）。
    """
    if kind not in ("category", "brand"):
        raise RiaValidationError(f"代码类型非法：{kind!r}（可选 category / brand）")
    text = "" if name_or_code is None else str(name_or_code).strip()
    if not text:
        raise RiaValidationError(
            "代码不能为空：请提供中文"
            + ("品类名（如 奶茶/快餐/咖啡）或 2–6 位行业分类代码" if kind == "category" else "品牌名或品牌代码")
        )

    # 1) 手工代码
    if kind == "category" and text.isdigit():
        return validate_category_code(text)
    if kind == "brand" and text.upper() == text and any(ch.isalpha() or ch.isdigit() for ch in text) and text.isalnum():
        return validate_brand_code(text)

    # 2) 字典中文名 / 别名
    entries = _entries(kind, path)
    for entry in entries:
        name = str(entry.get("name", "")).strip()
        aliases = [str(a).strip() for a in (entry.get("aliases") or [])]
        if text == name or text in aliases:
            return str(entry["code"]).strip()

    # 3) 大小写无关（仅品牌）
    lowered = text.lower()
    for entry in entries:
        name = str(entry.get("name", "")).strip().lower()
        aliases = [str(a).strip().lower() for a in (entry.get("aliases") or [])]
        if lowered == name or lowered in aliases:
            return str(entry["code"]).strip()

    names = available_names(kind, path)
    aliases = available_aliases(kind, path)
    hint = "、".join(names) if names else "（字典为空）"
    alias_hint = f"；常见中文别名：{'、'.join(aliases)}" if aliases else ""
    raise RiaValidationError(
        f"无法识别的{'行业分类' if kind == 'category' else '品牌'}：{text!r}。"
        f"已收录：{hint}{alias_hint}；也可以直接手工输入"
        + ("2–6 位数字分类代码。" if kind == "category" else "有效品牌代码（大写字母或数字，不能直接传中文品牌名）。")
    )


def resolve_codes(values: Any, *, kind: str = "category", path: Optional[str | Path] = None) -> list[str]:
    """解析多个中文名 / 代码，返回校验后的去重代码列表（最多 10 个）。"""
    if values is None:
        items: list[Any] = []
    elif isinstance(values, str):
        items = [v.strip() for v in values.split(",") if v.strip()]
    else:
        items = [v for v in values if v is not None and str(v).strip()]
    if not items:
        raise RiaValidationError(
            "查询代码不能为空：请提供中文品类名或 2–6 位分类代码（最多 10 个）"
            if kind == "category"
            else "查询代码不能为空：请提供品牌代码（大写字母或数字，最多 10 个）"
        )
    resolved = [resolve_code(item, kind=kind, path=path) for item in items]
    return validate_codes(resolved, mode=kind)


def code_summary(code: str, *, kind: str = "category", path: Optional[str | Path] = None) -> dict[str, Any]:
    """返回代码的中文名与来源标注（用于 UI/报告展示；未收录时标注为手工输入）。"""
    entry = describe_code(code, kind=kind, path=path)
    if entry is not None:
        return {
            "code": str(entry.get("code", "")),
            "name": str(entry.get("name", "")),
            "source": str(entry.get("source", "")),
            "verified": bool(entry.get("verified", False)),
            "note": entry.get("note"),
        }
    validator = validate_category_code if kind == "category" else validate_brand_code
    return {
        "code": validator(code),
        "name": "",
        "source": "user",
        "verified": False,
        "note": "用户手工输入的代码，未在本地字典中收录（格式已校验）",
    }
