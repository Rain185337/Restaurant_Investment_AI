"""验收（文档 / 依赖 / 自动化测试）：清单 25、26、27。

说明：
- 25：README/MODEL/DEMO/TESTING/SECURITY/FIXTURES/ARCHITECTURE 文档存在，关键口径/命令/文件引用与实际代码一致；
- 26：requirements 固定版本与已安装一致、入口文件与依赖可导入（全新 venv 与 `streamlit run` 的实测记录见 docs/ACCEPTANCE.md）；
- 27：测试分层文件齐全、`scripts/smoke.sh` 可执行、`docs/ACCEPTANCE.md` 包含 23 项逐项结论与执行记录。
"""
from __future__ import annotations

import importlib
import importlib.metadata as metadata
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_item25_docs_exist_and_match_model_defaults_and_commands():
    required_docs = [
        "README.md",
        "docs/MODEL.md",
        "docs/DEMO.md",
        "docs/TESTING.md",
        "docs/SECURITY.md",
        "docs/FIXTURES.md",
        "docs/ARCHITECTURE.md",
        "docs/ACCEPTANCE.md",
        "docs/notes/T0.md",
        "docs/notes/T1.md",
        "docs/notes/T2.md",
        "docs/notes/T3.md",
        "docs/notes/T4.md",
        "docs/notes/T5.md",
        "docs/notes/T6.md",
        "docs/notes/T7.md",
        "docs/notes/T8.md",
    ]
    for rel in required_docs:
        assert (ROOT / rel).is_file(), f"缺少文档：{rel}"
        assert len(_read(rel)) > 400, f"文档内容过短：{rel}"

    readme = _read("README.md")
    for token in (
        "LOCATION_PROVIDER",
        "RIA_LLM_PROVIDER",
        ".env.example",
        "streamlit run app.py",
        "pytest",
        "main.py",
        "scripts/demo.py",
        "scripts/smoke.sh",
        "不构成投资建议",
        "示例数据",
    ):
        assert token in readme, f"README 缺少关键说明：{token}"

    model = _read("docs/MODEL.md")
    for token in (
        "ria/calc/engine.py",
        "ria/revenue/model.py",
        "config/scenarios.yaml",
        "config/profile_rules.yaml",
        "config/cost_defaults.yaml",
        "RevenueEstimate",
        "参考店",
        "相对热度",
        "竞争修正",
        "可达修正",
        "画像规则",
        "风险规则",
        "回本",
    ):
        assert token in model, f"docs/MODEL.md 缺少关键口径：{token}"

    # 文档引用的关键实现/配置路径必须真实存在（文档与代码一致的最低检查）
    for rel in (
        "ria/calc/engine.py",
        "ria/revenue/model.py",
        "ria/report/rules.py",
        "ria/report/risks.py",
        "ria/report/builder.py",
        "ria/plans/service.py",
        "ria/location/provider.py",
        "ria/agent/dialogue.py",
        "config/scenarios.yaml",
        "config/profile_rules.yaml",
        "config/cost_defaults.yaml",
        "config/location_codes.yaml",
    ):
        assert (ROOT / rel).is_file(), f"文档引用的文件不存在：{rel}"

    demo = _read("docs/DEMO.md")
    for token in (
        "商场店",
        "社区店",
        "春熙路",
        "建设路",
        "参考店",
        "scripts/demo.py",
        "Streamlit",
        "mock",
        "真实 MCP",
        "检查清单",
    ):
        assert token in demo, f"docs/DEMO.md 缺少关键内容：{token}"

    testing = _read("docs/TESTING.md")
    for token in ("测试分层", "覆盖率", "真实 MCP", "基线", "pytest", "smoke.sh"):
        assert token in testing, f"docs/TESTING.md 缺少关键内容：{token}"

    security = _read("docs/SECURITY.md")
    for token in (".env", "AMAP_MCP_TOKEN", "密钥扫描", "轮换", "不构成投资建议"):
        assert token in security, f"docs/SECURITY.md 缺少关键内容：{token}"


def test_item26_dependencies_pinned_and_entrypoints_available():
    requirements = _read("requirements.txt")
    pins = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s#]+)$", requirements, flags=re.MULTILINE)
    assert len(pins) >= 6, f"requirements.txt 固定版本条目不足：{pins}"
    for name, version in pins:
        assert metadata.version(name) == version, (
            f"依赖版本与 requirements.txt 不一致：{name}=={version} 实际 {metadata.version(name)}"
        )

    dev_requirements = _read("requirements-dev.txt")
    assert "-r requirements.txt" in dev_requirements
    assert re.search(r"^pytest==", dev_requirements, flags=re.MULTILINE)
    assert re.search(r"^pytest-cov==", dev_requirements, flags=re.MULTILINE)
    for name in ("pytest", "pytest-cov"):
        assert metadata.version(name)

    # 关键依赖可导入（界面 / 表单 / 网络客户端）
    for module_name in ("streamlit", "pandas", "plotly", "yaml", "dotenv", "requests"):
        importlib.import_module(module_name)

    # 入口与配置
    app_source = _read("app.py")
    assert "ria.ui" in app_source or "run_app" in app_source
    assert (ROOT / "main.py").is_file()
    assert (ROOT / "scripts" / "demo.py").is_file()
    smoke = ROOT / "scripts" / "smoke.sh"
    assert smoke.is_file() and os.access(smoke, os.X_OK), "scripts/smoke.sh 必须存在且可执行"
    pyproject = _read("pyproject.toml")
    assert 'testpaths = ["tests"]' in pyproject
    assert 'pythonpath = ["."]' in pyproject
    # 依赖管理统一采用 uv：pyproject 声明依赖 + uv.lock 锁定（与 requirements 镜像一致）
    assert "[project]" in pyproject and "dependencies = [" in pyproject
    assert "streamlit==1.69.0" in pyproject and "PyYAML==6.0.5" in pyproject
    assert "[dependency-groups]" in pyproject and "pytest==9.2.0" in pyproject
    assert 'package = false' in pyproject  # 应用项目：uv sync 不构建 wheel
    assert ">=3.11" in pyproject
    uv_lock = ROOT / "uv.lock"
    assert uv_lock.is_file(), "缺少 uv.lock（uv lock 生成的锁定文件）"
    lock_text = uv_lock.read_text(encoding="utf-8")
    assert 'name = "streamlit"' in lock_text and 'version = "1.69.0"' in lock_text
    assert 'name = "pytest"' in lock_text and 'version = "9.2.0"' in lock_text
    readme_text = _read("README.md")
    assert "uv sync" in readme_text and "uv run" in readme_text and "uv.lock" in readme_text

    # 离线默认开关存在于代码（防止默认联网）
    assert "LOCATION_PROVIDER" in _read("ria/location/provider.py")
    assert "RIA_LLM_PROVIDER" in _read("ria/agent/llm.py")


def test_item27_automated_test_layers_and_acceptance_report():
    required_test_files = [
        "tests/conftest.py",
        "tests/unit/test_calc_legacy.py",
        "tests/unit/test_contracts.py",
        "tests/ui/test_app_flow.py",
        "tests/integration/test_contracts_provider.py",
        "tests/integration/test_contracts_services.py",
        "tests/integration/test_pipeline.py",
        "tests/e2e/test_full_flow_e2e.py",
        "tests/acceptance/test_baseline_regression.py",
        "tests/acceptance/test_acceptance_matrix.py",
        "tests/acceptance/test_acceptance_ui.py",
        "tests/acceptance/test_acceptance_docs.py",
        "tests/acceptance/test_acceptance_security.py",
    ]
    for rel in required_test_files:
        assert (ROOT / rel).is_file(), f"缺少测试文件：{rel}"

    test_files = list((ROOT / "tests").rglob("test_*.py"))
    assert len(test_files) >= 35, f"测试文件数偏少：{len(test_files)}"

    smoke = ROOT / "scripts" / "smoke.sh"
    assert smoke.is_file() and os.access(smoke, os.X_OK)
    smoke_text = _read("scripts/smoke.sh")
    for token in ("set -euo pipefail", "pytest", "main.py", "scripts/demo.py", "PASS", "FAIL"):
        assert token in smoke_text, f"smoke.sh 缺少关键步骤：{token}"

    acceptance = _read("docs/ACCEPTANCE.md")
    for token in ("23 项", "覆盖率", "smoke.sh", "全新", "Streamlit", "缺陷"):
        assert token in acceptance, f"docs/ACCEPTANCE.md 缺少章节内容：{token}"
    for item in (
        "7", "8", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19",
        "20", "21", "22", "23", "24", "25", "26", "27", "28", "29", "30",
    ):
        assert re.search(rf"\|\s*\**{item}\**\s*\|", acceptance), f"验收矩阵缺少清单项：{item}"
    assert len(re.findall(r"\|\s*PASS\s*\|", acceptance)) >= 23, "23 项未全部给出 PASS 结论"
