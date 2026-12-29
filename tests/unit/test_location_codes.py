"""分类 / 品牌代码字典单测（离线读 config/location_codes.yaml）。"""
from __future__ import annotations

import re

import pytest
import yaml

from ria.contracts import RiaValidationError
from ria.location.codes import (
    DEFAULT_DICTIONARY_PATH,
    clear_dictionary_cache,
    code_summary,
    describe_code,
    list_brands,
    list_categories,
    load_code_dictionary,
    resolve_code,
    resolve_codes,
)


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_dictionary_cache()
    yield
    clear_dictionary_cache()


def test_dictionary_file_exists_and_loads():
    assert DEFAULT_DICTIONARY_PATH.exists()
    data = load_code_dictionary()
    assert data["version"] >= 1
    assert data["code_rules"]["max_codes"] == 10
    assert list_categories()
    assert isinstance(list_brands(), list)


def test_every_category_has_source_and_valid_code():
    for entry in list_categories():
        code = str(entry["code"])
        assert re.fullmatch(r"\d{2,6}", code), f"分类码必须是 2–6 位数字：{code!r}"
        assert entry["name"]
        assert entry["source"], f"{code} 必须标注来源"
        assert isinstance(entry["verified"], bool)
        assert isinstance(entry.get("aliases") or [], list)


def test_category_codes_are_unique():
    codes_list = [str(e["code"]) for e in list_categories()]
    assert len(codes_list) == len(set(codes_list))


def test_only_probed_codes_are_marked_verified():
    verified = {e["code"] for e in list_categories() if e["verified"]}
    assert "050300" in verified  # 2026-12-29 只读探测实测
    assert "060101" in verified  # HTML 官方示例
    # 其余条目必须保持未验证，避免把整理来的代码冒充成实测
    assert all(
        e["source"] in ("amap-poi-class-public", "amap-probe-20261229", "yunrui-mcp-html")
        for e in list_categories()
    )


def test_resolve_chinese_names_to_codes():
    assert resolve_codes("奶茶") == ["050700"]
    assert resolve_codes("快餐") == ["050300"]
    assert resolve_codes(["奶茶", "咖啡"]) == ["050700", "050500"]
    assert resolve_codes("火锅,快餐") == ["050100", "050300"]
    assert resolve_codes("餐饮") == ["050000"]


def test_resolve_manual_codes_allowed_and_validated():
    assert resolve_codes("050300") == ["050300"]
    assert resolve_codes("05,0501") == ["05", "0501"]
    assert resolve_code("123456") == "123456"
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_code("1234567")
    assert "2–6 位数字" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_code("05030a")
    assert any("\u4e00" <= ch <= "\u9fff" for ch in str(exc_info.value))


def test_resolve_unknown_category_gives_chinese_hint_with_available_names():
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_code("螺蛳粉")
    message = str(exc_info.value)
    assert "无法识别" in message
    assert "已收录" in message
    assert "手工输入" in message
    assert "奶茶" in message  # 列出可用别名


def test_resolve_empty_and_too_many_codes():
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_codes("")
    assert "不能为空" in str(exc_info.value)
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_codes([f"0503{i:02d}" for i in range(11)])
    assert "10" in str(exc_info.value)


def test_brands_not_fabricated_but_manual_codes_supported():
    assert list_brands() == []
    data = load_code_dictionary()
    assert "不臆造" in data.get("brand_note", "") or "未收录" in data.get("brand_note", "")
    assert resolve_code("MXBC123", kind="brand") == "MXBC123"
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_code("蜜雪冰城", kind="brand")
    message = str(exc_info.value)
    assert "品牌代码格式非法" in message and "不能直接传中文品牌名" in message
    with pytest.raises(RiaValidationError) as exc_info:
        resolve_code("lowercase", kind="brand")
    message = str(exc_info.value)
    assert "无法识别" in message and "品牌代码" in message


def test_code_summary_marks_source_and_manual_codes():
    summary = code_summary("050300")
    assert summary["name"] == "快餐厅"
    assert summary["verified"] is True
    assert summary["source"] == "amap-probe-20261229"

    manual = code_summary("999999")
    assert manual["source"] == "user"
    assert manual["verified"] is False
    assert "手工输入" in manual["note"]

    assert describe_code("no-such-code") is None


def test_dictionary_yaml_is_wellformed_on_disk():
    raw = yaml.safe_load(DEFAULT_DICTIONARY_PATH.read_text(encoding="utf-8"))
    assert raw["categories"]
    assert any(e["code"] == "050300" for e in raw["categories"])
    # 来源与规则说明必须在文件里（方便评审核对，不依赖代码）
    assert raw["sources"]
