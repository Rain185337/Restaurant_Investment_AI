"""验收（文档 / 依赖 / 自动化测试）：清单 25、26、27（前端换栈 F11 口径）。

说明：
- 25：README / MODEL / DEMO / TESTING / SECURITY / FIXTURES / ARCHITECTURE / ACCEPTANCE 等文档存在，
  关键口径/命令/文件引用与实际代码一致；启动命令统一为 FastAPI + SPA（`uv run python app.py`）
  与 Vite dev（`cd frontend && npm run dev`），不再出现旧的 `streamlit run app.py` 与
  `tests/ui/test_app_*` 引用；
- 26：`requirements*.txt` 固定版本与已安装一致，FastAPI / Uvicorn / Pydantic / httpx 已固定，
  streamlit / pandas / plotly 已彻底移除（依赖与运行环境均不可导入），入口 `app.py` 启动
  `ria.api.app:app` 并托管 `frontend/dist`；
- 27：测试分层文件齐全（pytest 单元/集成/API/UI 纯函数 + Playwright E2E + 验收矩阵 + 冒烟），
  `scripts/smoke.sh` 可执行且包含前端构建校验 / FastAPI-SPA 启动 / Playwright 无头冒烟，
  `docs/ACCEPTANCE.md` 保留 23 项逐项结论与前端换栈验收章节。
"""
from __future__ import annotations

import importlib
import importlib.metadata as metadata
import importlib.util
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

OLD_STREAMLIT_ARTIFACTS = (
    "streamlit run app.py",
    "tests/ui/test_app_",
    "ria/ui/views_calc.py",
    "ria/ui/views_location.py",
    "ria/ui/charts.py",
)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _docs_without_notes() -> list[str]:
    """对外文档（不含 docs/notes 历史交接笔记，笔记允许记录旧栈痕迹）。"""
    docs = ["README.md"]
    for path in sorted((ROOT / "docs").glob("*.md")):
        docs.append(str(path.relative_to(ROOT)))
    return docs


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
        "docs/notes/F0.md",
        "docs/notes/F10.md",
        "docs/notes/F11.md",
    ]
    for rel in required_docs:
        assert (ROOT / rel).is_file(), f"缺少文档：{rel}"
        assert len(_read(rel)) > 400, f"文档内容过短：{rel}"

    readme = _read("README.md")
    for token in (
        "LOCATION_PROVIDER",
        "RIA_LLM_PROVIDER",
        ".env.example",
        "FastAPI",
        "Uvicorn",
        "Vite",
        "Playwright",
        "uv run python app.py",
        "npm run build",
        "npm run dev",
        "pytest",
        "main.py",
        "scripts/demo.py",
        "scripts/smoke.sh",
        "不构成投资建议",
        "示例数据",
        "uv sync",
        "uv run",
        "uv.lock",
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
        "ria/api/app.py",
        "ria/api/routers/meta.py",
        "ria/api/routers/dialogue.py",
        "ria/api/routers/location.py",
        "ria/api/routers/calc.py",
        "ria/api/routers/plans.py",
        "ria/api/routers/reports.py",
        "ria/ui/flows.py",
        "ria/ui/display.py",
        "frontend/src/App.tsx",
        "frontend/src/views/dialogue/index.tsx",
        "frontend/src/views/location/index.tsx",
        "frontend/src/views/calc/index.tsx",
        "frontend/src/views/report/index.tsx",
        "frontend/src/views/history/index.tsx",
        "frontend/src/components/charts/index.ts",
        "frontend/playwright.config.ts",
        "frontend/e2e/full-flow.spec.ts",
        "frontend/e2e/p0-p1-p2.spec.ts",
        "frontend/e2e/errors.spec.ts",
        "frontend/e2e/visual-motion-gates.spec.ts",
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
        "Playwright",
        "uv run python app.py",
    ):
        assert token in demo, f"docs/DEMO.md 缺少关键内容：{token}"

    testing = _read("docs/TESTING.md")
    for token in (
        "测试分层",
        "覆盖率",
        "真实 MCP",
        "基线",
        "pytest",
        "smoke.sh",
        "Playwright",
        "npx playwright test",
    ):
        assert token in testing, f"docs/TESTING.md 缺少关键内容：{token}"

    security = _read("docs/SECURITY.md")
    for token in (".env", "AMAP_MCP_TOKEN", "密钥扫描", "轮换", "不构成投资建议"):
        assert token in security, f"docs/SECURITY.md 缺少关键内容：{token}"

    architecture = _read("docs/ARCHITECTURE.md")
    for token in (
        "FastAPI",
        "Uvicorn",
        "React",
        "Vite",
        "ria/api/",
        "frontend/src/",
        "Playwright",
        "ria/ui/flows.py",
        "StaticFiles",
    ):
        assert token in architecture, f"docs/ARCHITECTURE.md 缺少关键内容：{token}"

    # 命令一致性：对外文档不得残留已退役的 Streamlit 启动命令或旧 AppTest 文件引用
    for rel in _docs_without_notes():
        text = _read(rel)
        for old in OLD_STREAMLIT_ARTIFACTS:
            assert old not in text, f"{rel} 仍残留旧 Streamlit 引用：{old}"
    for rel in ("README.md", "docs/TESTING.md", "docs/DEMO.md", "docs/ACCEPTANCE.md"):
        text = _read(rel)
        assert "uv run python app.py" in text, f"{rel} 缺少新栈启动命令：uv run python app.py"
        assert "bash scripts/smoke.sh" in text, f"{rel} 缺少一键冒烟命令：bash scripts/smoke.sh"
    for rel in ("docs/TESTING.md", "docs/ACCEPTANCE.md", "README.md"):
        assert "npx playwright test" in _read(rel), f"{rel} 缺少 Playwright E2E 命令：npx playwright test"


def test_item26_dependencies_pinned_and_entrypoints_available():
    requirements = _read("requirements.txt")
    pin_re = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?==([^\s#]+)$", flags=re.MULTILINE)
    pins = dict(pin_re.findall(requirements))
    assert len(pins) >= 6, f"requirements.txt 固定版本条目不足：{pins}"
    for name, version in pins.items():
        assert metadata.version(name) == version, (
            f"依赖版本与 requirements.txt 不一致：{name}=={version} 实际 {metadata.version(name)}"
        )

    # 新栈依赖已固定
    for required in ("fastapi", "uvicorn", "pydantic", "requests", "python-dotenv", "PyYAML"):
        assert required in pins, f"requirements.txt 缺少运行依赖固定：{required}"

    dev_requirements = _read("requirements-dev.txt")
    assert "-r requirements.txt" in dev_requirements
    assert re.search(r"^pytest==", dev_requirements, flags=re.MULTILINE)
    assert re.search(r"^pytest-cov==", dev_requirements, flags=re.MULTILINE)
    assert re.search(r"^httpx==", dev_requirements, flags=re.MULTILINE)
    for name in ("pytest", "pytest-cov", "httpx"):
        assert metadata.version(name)

    # 旧 Streamlit 依赖已彻底移除（依赖声明与运行环境均不可导入）
    pyproject = _read("pyproject.toml")
    requirements_dev_lower = dev_requirements.lower()
    for removed in ("streamlit", "pandas", "plotly"):
        assert removed not in requirements.lower(), f"requirements.txt 仍包含已退役依赖：{removed}"
        assert removed not in requirements_dev_lower, f"requirements-dev.txt 仍包含已退役依赖：{removed}"
        assert f'"{removed}' not in pyproject.lower(), f"pyproject.toml 仍声明已退役依赖：{removed}"
        assert importlib.util.find_spec(removed) is None, f"运行环境仍可导入已退役依赖：{removed}"

    # 新栈依赖可导入（后端 API / 表单 / 网络客户端 / 测试）
    for module_name in ("fastapi", "uvicorn", "pydantic", "httpx", "yaml", "dotenv", "requests"):
        importlib.import_module(module_name)

    # 入口与配置：app.py 启动 FastAPI + 托管 frontend/dist
    app_source = _read("app.py")
    assert "uvicorn" in app_source and ("ria.api.app:app" in app_source or "ria.api.app" in app_source)
    assert "frontend" in app_source and "dist" in app_source
    assert "run_app" not in app_source and "ria.ui.main" not in app_source
    assert (ROOT / "main.py").is_file()
    assert (ROOT / "scripts" / "demo.py").is_file()
    smoke = ROOT / "scripts" / "smoke.sh"
    assert smoke.is_file() and os.access(smoke, os.X_OK), "scripts/smoke.sh 必须存在且可执行"
    assert 'testpaths = ["tests"]' in pyproject
    assert 'pythonpath = ["."]' in pyproject
    # 依赖管理统一采用 uv：pyproject 声明依赖 + uv.lock 锁定（与 requirements 镜像一致）
    assert "[project]" in pyproject and "dependencies = [" in pyproject
    assert "fastapi==" in pyproject and "uvicorn" in pyproject and "pydantic==" in pyproject
    assert "PyYAML==6.0.5" in pyproject
    assert "[dependency-groups]" in pyproject and "pytest==9.2.0" in pyproject and "httpx==" in pyproject
    assert "package = false" in pyproject  # 应用项目：uv sync 不构建 wheel
    assert ">=3.11" in pyproject
    uv_lock = ROOT / "uv.lock"
    assert uv_lock.is_file(), "缺少 uv.lock（uv lock 生成的锁定文件）"
    lock_text = uv_lock.read_text(encoding="utf-8")
    for locked in ("fastapi", "uvicorn", "pydantic", "pytest", "httpx"):
        assert f'name = "{locked}"' in lock_text, f"uv.lock 缺少锁定包：{locked}"
    for removed in ("streamlit", "pandas", "plotly"):
        assert f'name = "{removed}"' not in lock_text, f"uv.lock 仍锁定已退役依赖：{removed}"
    assert 'name = "pytest"' in lock_text and 'version = "9.2.0"' in lock_text
    readme_text = _read("README.md")
    assert "uv sync" in readme_text and "uv run" in readme_text and "uv.lock" in readme_text

    # 离线默认开关存在于代码（防止默认联网）
    assert "LOCATION_PROVIDER" in _read("ria/location/provider.py")
    assert "RIA_LLM_PROVIDER" in _read("ria/agent/llm.py")

    # 前端构建工具链：Playwright 已声明（E2E 与视觉/动效门禁）
    package_json = _read("frontend/package.json")
    assert '"@playwright/test"' in package_json
    assert '"test:e2e"' in package_json
    assert (ROOT / "frontend/playwright.config.ts").is_file()


def test_item27_automated_test_layers_and_acceptance_report():
    required_test_files = [
        "tests/conftest.py",
        "tests/unit/test_calc_legacy.py",
        "tests/unit/test_contracts.py",
        "tests/ui/test_ui_helpers.py",
        "tests/api/conftest.py",
        "tests/api/test_api_meta.py",
        "tests/api/test_api_dialogue.py",
        "tests/api/test_api_location.py",
        "tests/api/test_api_calc.py",
        "tests/api/test_api_plans.py",
        "tests/api/test_api_reports.py",
        "tests/integration/test_contracts_provider.py",
        "tests/integration/test_contracts_services.py",
        "tests/integration/test_pipeline.py",
        "tests/e2e/conftest.py",
        "tests/e2e/helpers.py",
        "tests/e2e/test_full_flow_e2e.py",
        "tests/acceptance/test_baseline_regression.py",
        "tests/acceptance/test_acceptance_matrix.py",
        "tests/acceptance/test_acceptance_ui.py",
        "tests/acceptance/test_acceptance_docs.py",
        "tests/acceptance/test_acceptance_security.py",
    ]
    for rel in required_test_files:
        assert (ROOT / rel).is_file(), f"缺少测试文件：{rel}"

    # 浏览器侧 E2E 与视觉/动效门禁（Playwright）
    for rel in (
        "frontend/playwright.config.ts",
        "frontend/e2e/helpers.ts",
        "frontend/e2e/full-flow.spec.ts",
        "frontend/e2e/p0-p1-p2.spec.ts",
        "frontend/e2e/errors.spec.ts",
        "frontend/e2e/visual-motion-gates.spec.ts",
    ):
        assert (ROOT / rel).is_file(), f"缺少 Playwright 测试产物：{rel}"

    # 已退役的 Streamlit AppTest 文件不得回流
    legacy = list((ROOT / "tests" / "ui").glob("test_app_*.py"))
    assert legacy == [], f"旧 Streamlit AppTest 文件仍在：{[str(p.relative_to(ROOT)) for p in legacy]}"
    assert not (ROOT / "tests" / "ui" / "helpers.py").exists()

    test_files = list((ROOT / "tests").rglob("test_*.py"))
    assert len(test_files) >= 35, f"测试文件数偏少：{len(test_files)}"

    smoke = ROOT / "scripts" / "smoke.sh"
    assert smoke.is_file() and os.access(smoke, os.X_OK)
    smoke_text = _read("scripts/smoke.sh")
    for token in (
        "set -euo pipefail",
        "pytest",
        "main.py",
        "scripts/demo.py",
        "PASS",
        "FAIL",
        "/api/v1/health",
        "frontend/dist",
        "playwright",
    ):
        assert token in smoke_text, f"smoke.sh 缺少关键步骤：{token}"

    acceptance = _read("docs/ACCEPTANCE.md")
    for token in ("23 项", "覆盖率", "smoke.sh", "全新", "Streamlit", "缺陷"):
        assert token in acceptance, f"docs/ACCEPTANCE.md 缺少章节内容：{token}"
    for token in ("前端换栈验收", "Playwright", "reduced-motion", "构建产物"):
        assert token in acceptance, f"docs/ACCEPTANCE.md 缺换栈验收记录：{token}"
    for item in (
        "7", "8", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19",
        "20", "21", "22", "23", "24", "25", "26", "27", "28", "29", "30",
    ):
        assert re.search(rf"\|\s*\**{item}\**\s*\|", acceptance), f"验收矩阵缺少清单项：{item}"
    assert len(re.findall(r"\|\s*PASS\s*\|", acceptance)) >= 23, "23 项未全部给出 PASS 结论"
