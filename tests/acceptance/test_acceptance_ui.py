"""验收（用户可见文案）：清单 28 中文界面与中文报告；并覆盖 23/29 的界面侧展示。

前端换栈（F11）后不再使用 Streamlit AppTest / Plotly；改为两层校验：
1. **真实 FastAPI + 前端构建产物**（本文件）：`GET /` 返回中文 SPA、`/assets/*` 可访问、
   构建 JS 内含 5 视图与固定合规/中文文案；`/api/v1/*` 的中文标签、mock 徽标、口径提示、
   免责声明、中文报告文件名与下载内容逐项断言（业务数值由真实引擎给出）；
2. **浏览器侧真实交互**（`frontend/e2e/*.spec.ts` · Playwright）：全流程、P0/P1/P2 决策链路、
   错误路径与 SKILL.md §9 视觉/动效/响应式/键盘门禁（含真实下载文件名与 Markdown 内容）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.ui import flows

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
E2E = ROOT / "frontend" / "e2e"


@pytest.fixture
def api(client=None):
    """真实 FastAPI TestClient（离线 mock；tmp_path 隔离，不写 data/）。"""
    from fastapi.testclient import TestClient

    from ria.api.app import app
    from ria.api.deps import reset_session_store

    reset_session_store()
    with TestClient(app) as test_client:
        yield test_client
    reset_session_store()


def _dist_index() -> str:
    index = DIST / "index.html"
    assert index.is_file(), "缺少前端构建产物 frontend/dist/index.html（cd frontend && npm run build）"
    return index.read_text(encoding="utf-8")


def _entry_assets() -> tuple[str, str]:
    html = _dist_index()
    js = re.search(r'src="(/assets/index-[^"]+\.js)"', html)
    css = re.search(r'href="(/assets/index-[^"]+\.css)"', html)
    assert js and css, f"dist/index.html 未引用入口 JS/CSS：{html}"
    return js.group(1), css.group(1)


def test_item28_frontend_bundle_chinese_copy_and_no_external_cdn(api):
    """前端构建产物：中文标题 / 5 视图 / 固定合规文案齐全；零外链 CDN。"""
    html = _dist_index()
    assert 'lang="zh-CN"' in html
    assert "餐饮开店选址与投资测算" in html

    js_path, css_path = _entry_assets()
    js_resp = api.get(js_path)
    assert js_resp.status_code == 200 and len(js_resp.text) > 10_000, "入口 JS 不可访问"
    css_resp = api.get(css_path)
    assert css_resp.status_code == 200 and len(css_resp.text) > 1_000, "入口 CSS 不可访问"

    bundle = js_resp.text
    for keyword in (
        # 5 视图导航
        "对话开户",
        "点位数据",
        "测算对比",
        "版本历史",
        # 固定合规与口径
        "示例数据（mock，非实时）",
        "实时 MCP 数据",
        "指数不是人数",
        "本工具与生成报告均不构成投资建议",
        "规则抽取模式",
        # 关键交互文案
        "待确认假设",
        "生成方案",
        "位置数据快照",
        "实地踩点回填",
        "客群画像",
        "TGI",
        "静态回本",
        "保本日客流",
        "批量筛选",
        "帕累托",
        "四维利润偏差归因",
        "经验贝叶斯",
        "租约与加盟合同生命周期",
        "下载 Markdown 报告",
        "最值得先核实的三件事",
    ):
        assert keyword in bundle, f"前端构建产物缺少中文文案：{keyword}"

    # 零外链 CDN / 远程脚本（离线自包含）
    for banned in ("cdn.jsdelivr", "unpkg.com", "cdnjs", "googleapis", "fonts.gstatic", "cdn."):
        assert banned not in html and banned not in css_resp.text, f"前端产物出现外链 CDN：{banned}"
    assert not re.search(r'<script[^>]+src="https?://', html), "index.html 不得加载远程脚本"
    assert not re.search(r'<link[^>]+href="https?://', html), "index.html 不得加载远程样式"

    # SPA 路由回退（前端 5 视图同源刷新不 404）
    for path in ("/", "/calc", "/history"):
        resp = api.get(path)
        assert resp.status_code == 200, f"SPA 路由回退失败：{path}"
        assert "餐饮开店选址与投资测算" in resp.text

    # 前端源码目录树与 5 视图 + 11 图表套件存在
    for rel in (
        "frontend/src/App.tsx",
        "frontend/src/views/dialogue/index.tsx",
        "frontend/src/views/location/index.tsx",
        "frontend/src/views/calc/index.tsx",
        "frontend/src/views/report/index.tsx",
        "frontend/src/views/history/index.tsx",
        "frontend/src/api/client.ts",
        "frontend/src/store/workspace.tsx",
        "frontend/src/components/charts/index.ts",
    ):
        assert (ROOT / rel).is_file(), f"缺少前端源码文件：{rel}"
    charts_index = (ROOT / "frontend/src/components/charts/index.ts").read_text(encoding="utf-8")
    for chart in (
        "CashflowTimelineChart",
        "ScenarioBarChart",
        "HourlyTrafficChart",
        "DailyTrafficChart",
        "DistributionBarChart",
        "TgiChart",
        "TornadoChart",
        "MonteCarloHistChart",
        "ParetoScatterChart",
        "RankingRadarChart",
        "WaterfallChart",
    ):
        assert chart in charts_index, f"charts/index.ts 缺少纯 SVG 图表组件：{chart}"


def test_item28_chinese_ui_and_chinese_report(api):
    """中文界面与中文报告：Web API 中文标签 / mock 徽标 / 口径提示 / 中文报告文件名与下载内容。"""
    health = api.get("/api/v1/health").json()
    assert health["status"] == "ok"
    assert health["provider_mode"] == "mock" and health["llm_mode"] == "rule"

    meta = api.get("/api/v1/meta").json()
    assert meta["view_names"] == list(flows.VIEW_NAMES)
    assert meta["llm_mode_text"] == "规则抽取模式"
    assert meta["default_provider_mode"] == "mock" and meta["default_month"] == "202609"
    assert meta["badges"]["mock"] == "示例数据（mock，非实时）"
    assert "指数不是人数" in meta["badges"]["index_note"]
    assert "月均非实时" in meta["badges"]["index_note"]
    assert "不构成投资建议" in meta["badges"]["disclaimer"]
    assert meta["demo_sentence"] == flows.DEMO_SENTENCE
    assert {item["label"] for item in meta["store_type_options"]} >= {"商场店", "社区店"}
    assert {item["label"] for item in meta["templates"]} >= {"商场店", "社区店"}
    for group in ("基础信息", "一次性投入", "月度经营", "经营节奏", "情景参数"):
        assert group in meta["cost_param_groups"], f"缺少参数分组：{group}"
    assert meta["param_field_meta"]["monthly_rent"]["label"] == "月租金"
    assert meta["param_field_meta"]["store_area"]["label"] == "面积"

    # ---- 1) 对话开户：中文标签 + 待确认门禁 ----
    session = api.post("/api/v1/sessions", json={}).json()
    assert session["llm_mode_text"] == "规则抽取模式"
    session_id = session["session_id"]
    turn = api.post(
        f"/api/v1/sessions/{session_id}/messages", json={"text": flows.DEMO_SENTENCE}
    ).json()
    slots = {slot["field_id"]: slot for slot in turn["session"]["slots"]}
    expected_labels = {
        "city": "城市",
        "business_district": "商圈/区域",
        "category": "品类",
        "brand": "品牌",
        "store_type": "店型",
        "area_sqm": "面积（㎡）",
        "budget": "总预算（元）",
        "experience": "经营经验",
        "involvement": "在店程度",
        "risk_preference": "风险偏好",
    }
    for field_id, label in expected_labels.items():
        assert slots[field_id]["label"] == label, f"槽位中文标签不符：{field_id}"
    assert slots["store_type"]["status"] == "ai_inferred_unconfirmed"
    assert slots["store_type"]["is_pending"] is True
    assert slots["area_sqm"]["display_value"] == "40 ㎡"
    assert "万元" in slots["budget"]["display_value"]
    assert turn["session"]["can_generate"] is False
    assert turn["session"]["key_progress"]["total"] == 10
    assert turn["session"]["next_question"]["label"] == "品牌"
    assert "确认" in turn["turn"]["reply"] or "待确认" in turn["turn"]["reply"]

    # 未确认不得进入方案：确认店型 + 补品牌后才可生成
    confirmed = api.post(
        f"/api/v1/sessions/{session_id}/slots/store_type/confirm", json={}
    ).json()
    store_slot = next(item for item in confirmed["slots"] if item["field_id"] == "store_type")
    assert store_slot["status"] == "confirmed" and store_slot["display_value"] == "社区店"
    assert confirmed["can_generate"] is False
    api.post(f"/api/v1/sessions/{session_id}/messages", json={"text": "还没想好品牌"})
    plan = api.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}).json()
    assert "成都" in plan["plan_name"] and "奶茶" in plan["plan_name"]
    assert plan["params"]["extras"]["defaults_used"] is True  # R3：初始为示例默认值
    assert any(item.get("field_id") == "store_type" and item.get("action") == "confirm" for item in plan["confirmations"])

    # ---- 2) 位置页：中文图表/表格文案、mock 徽标与「指数不是人数 / 月均非实时」 ----
    sites = api.get("/api/v1/location/samples").json()["sites"]
    assert {site["id"] for site in sites} == {"mock-community-jianshe", "mock-mall-chunxi"}
    assert all(site["name"].startswith("示例·") for site in sites)
    community = next(site for site in sites if site["id"] == "mock-community-jianshe")
    snapshot_body = api.post(
        "/api/v1/location/snapshot",
        json={"site": community, "month": "202609", "mode": "mock"},
    ).json()
    snapshot = snapshot_body["snapshot"]
    display = snapshot_body["display"]
    assert snapshot["is_mock"] is True
    assert display["badge"] == "示例数据（mock，非实时）"
    assert "指数不是人数" in display["index_note"] and "月均非实时" in display["index_note"]
    assert display["month"] == "202609"
    metric_labels = " ".join(
        f'{item["label"]} {item["value"]}' for item in display["demographics"]["metrics"]
    )
    for keyword in ("常驻客群规模指数", "统计口径", "到访客流指数", "不是人数"):
        assert keyword in metric_labels, f"客群规模口径缺少：{keyword}"
    demographics = display["demographics"]
    assert demographics["age"] and demographics["gender"]
    assert demographics["consumption"] and demographics["dining_consumption"]
    assert demographics["dining_preference"]
    assert isinstance(demographics["tgi"], list)  # mock 夹具无 TGI 时前端优雅降级空态
    assert {item["label"] for item in display["daily_traffic"]} == {"工作日", "周末", "节假日"}
    assert len(display["hourly_traffic"]) >= 3  # mock 夹具仅覆盖部分时段（不臆造缺失小时）
    assert "点位数量可能包含同一商场分区" in display["competition"]["note"]
    comp_labels = {row["label"] for row in display["competition"]["rows"]}
    assert {"分类", "统计半径（米）", "同类点位数量", "同类点位密度（个/km²）"} <= comp_labels
    reach_labels = {row["label"] for row in display["reach"]["rows"]}
    assert {"步行", "骑行"} <= reach_labels
    assert display["sources"] and all(item["source_label"] for item in display["sources"])
    assert any("示例数据" in item["kind_label"] or "示例" in item["source_label"] for item in display["sources"])

    # ---- 3) 测算页：中文参数标签 + 规则适配 + 三情景/敏感性/龙卷风 + 来源标记 ----
    template = api.post(
        "/api/v1/calc/apply-template",
        json={"template_key": "mall", "profile": plan["profile"], "base_params": plan["params"]},
    ).json()
    assert template["template_label"] == "商场店"
    assert template["params"]["monthly_rent"] == 12000.0
    assert template["summary_rows"], "模板要点（中文）为空"
    mall = next(site for site in sites if site["id"] == "mock-mall-chunxi")
    mall_snapshot = api.post(
        "/api/v1/location/snapshot",
        json={"site": mall, "month": "202609", "mode": "mock"},
    ).json()["snapshot"]
    evaluated = api.post(
        "/api/v1/calc/evaluate",
        json={
            "profile": plan["profile"],
            "params": template["params"],
            "snapshot": mall_snapshot,
        },
    ).json()
    calc = evaluated["calc"]
    assert calc["total_initial_investment"] == 315000.0
    assert isinstance(calc["monthly_net_profit"], (int, float))
    assert "payback_months" in calc  # null 表示按当前参数不可回本（中文展示「不可回本」）
    assert calc["break_even_daily_customers"] > 0
    assert calc["scenarios"]["optimistic"] and calc["scenarios"]["pessimistic"]
    assert calc["sensitivity"] and calc["tornado"]
    assert all(item["source"] is not None and item["source"]["kind"] == "assumption" for item in (
        calc["initial_investment_items"] + calc["monthly_cost_items"]
    ))
    assert not any(source["kind"] == "user" for source in calc["sources"])
    # R4：界面规则表带 calc（商场店 315,000 > 300,000 → budget_over）
    rules = evaluated["profile_rules"]["rules"]
    budget_rule = next(rule for rule in rules if rule["rule"] == "budget_over")
    assert "超预算" in budget_rule["label"]
    assert budget_rule["before"] == 315000.0 and budget_rule["after"] == 300000.0
    assert "超支 15,000 元" in budget_rule["reason"]
    # 固定中文标签（前端直接消费的 evaluate 结果字段）
    assert calc["scenarios"]["neutral"]["label"] in {"中性", "中性情景"}
    evidence_text = " ".join(
        str(value)
        for value in (
            evaluated["revenue"]["calibration_note"],
            evaluated["revenue"]["warnings"],
            [risk["title"] for risk in evaluated["decision_support"]["risks"]],
        )
    )
    assert "未校准" in evidence_text or "未校准" in str(evaluated["revenue"])
    assert "示例数据" in evidence_text or "示例" in str(evaluated["revenue"]["warnings"])
    assert "指数" in evidence_text and "不是人数" in evidence_text
    assert evaluated["revenue"]["relative_heat"] is not None
    assert evaluated["decision_support"]["decision_gate"]["gate_label"]
    assert evaluated["decision_support"]["decision_gate"]["gate_text"]

    # R3：勾选「已按实际报价核对」（defaults_confirmed=True）→ defaults_used=False、来源转用户输入
    confirmed_eval = api.post(
        "/api/v1/calc/evaluate",
        json={
            "profile": plan["profile"],
            "params": template["params"],
            "snapshot": mall_snapshot,
            "defaults_confirmed": True,
        },
    ).json()
    assert confirmed_eval["effective_params"]["extras"]["defaults_used"] is False
    assert any(source["kind"] == "user" for source in confirmed_eval["calc"]["sources"])
    assert "COST_DEFAULTS_USED" not in {
        risk["code"] for risk in confirmed_eval["decision_support"]["risks"]
    }
    assert "COST_DEFAULTS_USED" in {
        risk["code"] for risk in evaluated["decision_support"]["risks"]
    }

    # ---- 4) 报告页：中文关键文案 + 免责声明 + 中文文件名 + 下载内容一致 ----
    saved = api.post(
        "/api/v1/versions",
        json={
            "plan_name": plan["plan_name"],
            "label": "社区店方案（中文报告）",
            "confirmed": True,
            "profile": plan["profile"],
            "params": {**template["params"], "extras": {**template["params"].get("extras", {}), "defaults_used": True}},
            "site": community,
            "snapshot": snapshot,
            "revenue": evaluated["revenue"],
            "calc": calc,
            "confirmations": plan["confirmations"],
        },
    ).json()
    version_id = saved["version"]["version_id"]
    report_body = api.post("/api/v1/reports/build", json={"version_id": version_id}).json()
    report = report_body["report"]
    markdown = report_body["markdown"]
    assert report is not None and markdown
    for keyword in (
        "不构成投资建议",
        "免责声明",
        "示例数据",
        "指数不是人数",
        "非实时",
        "数据来源",
        "假设",
        "最值得先核实的三件事",
        "COST_DEFAULTS_USED",
    ):
        assert keyword in markdown, f"报告 Markdown 缺少中文文案：{keyword}"
    assert report_body["defaults_used"] is True
    assert report["meta"].get("defaults_used") is True
    assert report["meta"].get("is_mock") is True
    assert "COST_DEFAULTS_USED" in [item["code"] for item in report["risks"]]
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in markdown, f"报告出现绝对化措辞：{word}"

    filename = report_body["filename"]
    assert re.match(r"^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$", filename), filename
    download = api.post(
        "/api/v1/reports/download", json={"filename": filename, "markdown": markdown}
    )
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("text/markdown")
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "filename*=UTF-8''" in disposition
    assert download.text == markdown
    assert "不构成投资建议" in download.text
    # 报告章节目录（前端 ReportReader 直接消费的字段）
    for item in report["sections"]:
        assert item.get("title"), "报告章节缺少中文标题"
    section_titles = " ".join(item["title"] for item in report["sections"])
    for keyword in ("关键指标", "风险", "免责声明"):
        assert keyword in section_titles, f"报告章节缺少：{keyword}"


def test_f11_playwright_e2e_and_visual_gates_present():
    """F11 门禁：4 组 Playwright E2E 规格 + 配置（离线环境 / webServer / 1440×900 与 390×844 / reduced-motion）齐全。"""
    config = (ROOT / "frontend/playwright.config.ts").read_text(encoding="utf-8")
    for token in (
        "webServer",
        "baseURL",
        "RIA_DB_PATH",
        "RIA_LOCATION_CACHE_PATH",
        "LOCATION_PROVIDER",
        "RIA_LLM_PROVIDER",
        "RIA_REAL_MCP",
        "RIA_DATA_MONTH",
        "127.0.0.1",
    ):
        assert token in config, f"playwright.config.ts 缺少：{token}"
    assert "8010" in config, "webServer 默认端口应为 8010（避免冲突）"

    specs = {
        "full-flow.spec.ts": (
            "待确认假设",
            "保存为新版本",
            "生成对比",
            "回退到该版本",
            "确认后应用该版本",
            "下载 Markdown 报告",
            "不构成投资建议",
            "suggestedFilename",
        ),
        "p0-p1-p2.spec.ts": (
            "招商",
            "红线拦截",
            "蒙特卡洛",
            "淡旺季",
            "帕累托",
            "雷达",
            "NPV",
            "IRR",
            "录入该月实绩",
            "四维",
            "我的真实参考店",
        ),
        "errors.spec.ts": (
            "统计月份",
            "参数校验未通过",
            "一键切回示例数据",
            "应用被拒绝",
        ),
        "visual-motion-gates.spec.ts": (
            "1440",
            "390",
            "scrollWidth",
            "console",
            "pageerror",
            "reducedMotion",
            "data-reveal",
            "opacity",
            "gzip",
            "Tab",
            "Enter",
            "Escape",
        ),
    }
    for name, tokens in specs.items():
        path = E2E / name
        assert path.is_file(), f"缺少 Playwright 规格：frontend/e2e/{name}"
        source = path.read_text(encoding="utf-8")
        for token in tokens:
            assert token in source, f"{name} 缺少门禁断言关键字：{token}"
    helpers = E2E / "helpers.ts"
    assert helpers.is_file(), "缺少 frontend/e2e/helpers.ts"
    helper_src = helpers.read_text(encoding="utf-8")
    for token in ("127.0.0.1", "localhost", "console", "pageerror", "route"):
        assert token in helper_src, f"helpers.ts 缺少离线/护栏断言：{token}"

    # E2E 与验收层不再引用 Streamlit
    for rel in ("tests/e2e/conftest.py", "tests/e2e/helpers.py", "tests/e2e/test_full_flow_e2e.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for banned in ("from stream" + "lit", "import stream" + "lit", "App" + "Test.from_file"):
            assert banned not in text, f"{rel} 仍引用旧 Streamlit 测试框架：{banned}"
    ui_src = (ROOT / "tests/acceptance/test_acceptance_ui.py").read_text(encoding="utf-8")
    assert "from stream" + "lit" not in ui_src
    assert ("plotly" + "_chart") not in ui_src
