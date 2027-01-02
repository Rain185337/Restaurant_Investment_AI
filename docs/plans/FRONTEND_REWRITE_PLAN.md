# 餐饮开店选址与投资测算 Agent — 独立 Web 前端 + Python API 重写开发计划

> 版本：v1.0（2027-01-02）
> 状态：**待执行（原型已确认，可按 Wave 派发子 Agent）**
> 视觉与动效基准：[SKILL.md](../../SKILL.md)（`luminous-motion-landing`）与已验收原型 [frontend/prototype/index.html](../../frontend/prototype/index.html)
> 配套派发清单：[docs/plans/frontend_rewrite_dispatch.json](./frontend_rewrite_dispatch.json)（可直接用于并发派发 `F0`–`F11` 子 Agent）

---

## 0. 终局目标、架构红线与非目标

### 0.1 目标形态

彻底退役 Streamlit 前端（`app.py`、`ria/ui/{main,sections,widgets,views_*,charts}.py`、`streamlit` / `pandas` / `plotly` 依赖），构建**独立 Web 前端（React + TypeScript + Vite）+ Python REST API 后端（FastAPI + Uvicorn）**：

1. **视觉与交互气质**（延续已验收原型 [frontend/prototype/index.html](../../frontend/prototype/index.html)）：
   - 亮底（`#f7f7f8`）、白卡（`#ffffff`）、大留白、黑药丸作为全页唯一重物（`#0a0a0b`）、一处克制的低对比呼吸光场（仅首屏）、极克制的橙色焦点/标记（`#ff6a3d`）。
   - **简约高效优先**：工具界面不做滚动劫持或廉价动画堆砌，用「渐进式披露（Collapsible / Tab / Sticky KPI Ribbon）」把原 Streamlit 1,859 行测算页收敛为清晰、低认知负荷的工作台。
   - **克制灵动**：每屏只有一个视觉/动效主角（进场 reveal、KPI count-up、SVG 曲线绘制、条形生长、环形进度、确认微闪），全部严格支持 `prefers-reduced-motion: reduce`。
2. **100% 功能对齐既有能力（基线 + P0 + P1 + P2）**：
   - 5 个主视图完整迁移：`01 对话开户`、`02 点位与位置数据`、`03 测算与方案对比`、`04 报告`、`05 版本历史`。
   - 完整保留并透出 P0（宏观/中观位置特征诊断、多点位相对校准、三层决策门禁、逆向保本底线、招商口径核验）、P1（双渠道堂食/外卖 UE、产能上限、淡旺季现金流、蒙特卡洛概率压力测试、实地踩点回填闭环）、P2（多候选点位批量筛选与帕累托前沿、租约与加盟合同生命周期 NPV/IRR、投后实绩回填与四维归因/经验贝叶斯自校准）。
3. **单命令离线可运行**：
   - 构建后的静态前端（`frontend/dist/`）直接由 FastAPI 托管（`uv run python app.py` 或 `uv run uvicorn ria.api.app:app`），`LOCATION_PROVIDER=mock` + `RIA_LLM_PROVIDER=none` 下 **0 外网请求、0 CDN、0 MCP 积分消耗** 跑通全流程。
   - 开发期支持 Vite dev server（`:5173`）代理 `/api/*` → FastAPI（`:8000`）。

### 0.2 不可触碰的架构红线

1. **核心领域层与冻结契约零破坏**：
   - `ria/contracts.py` **只读不改**（`git diff HEAD -- ria/contracts.py` 必须为空）。
   - `ria/calc/**`、`ria/revenue/**`、`ria/report/**`、`ria/plans/**`、`ria/location/**`、`ria/agent/**`、`ria/scenarios/**`、`investment_calculator.py`、`main.py`、`config/*.yaml` **不改业务逻辑**。
   - `python3 main.py` 旧基线数值 **0 漂移**（初始 `305000`、月营收 `81000`、成本 `63850`、净利 `17150`、回本 `17.78`、保本 `101.14→102`、月保本营收 `54615.38`）。
2. **复用纯 Python 编排层（禁止在 API 或前端重写财务公式）**：
   - 经代码核查，`ria/ui/flows.py`（1,447 行）与 `ria/ui/display.py`（905 行）**完全不依赖 Streamlit / Pandas / Plotly**，且被 `scripts/eval_strategy_benchmark.py` 及多个单测引用。
   - **保留 `ria/ui/flows.py` 与 `ria/ui/display.py`**，`ria/api/` 直接调用 `ria.ui.flows` / `ria.ui.display` / `ria.*` 服务层；API 层与前端**严禁**写财务公式、直连 SQLite（`sqlite3.connect`）或绕过 `ria.location` 发网络请求。
3. **确认门禁与合规口径零退化**：
   - 对话待确认槽位（`ai_inferred_unconfirmed`）未经用户显式确认不得进入方案、测算与报告。
   - 未确认版本（`draft`）不得直接 `apply`，必须返回中文拒绝原因。
   - 经验贝叶斯自校准建议默认不自动生效，必须由用户显式确认。
   - 界面固定保留并透出：`示例数据（mock，非实时）` / `实时 MCP 数据` 徽标、`指数不是人数 / 月均非实时` 口径提示、`本工具与生成报告均不构成投资建议` 免责声明；报告全文 `FORBIDDEN_ABSOLUTE_WORDS` **0 命中**。
4. **安全与依赖纪律**：
   - 不引入 `numpy` / `scipy` / `statsmodels` 等数值重依赖（满足 `test_p1_ac9` / `test_p2_ac9`）；核心业务模块保持纯标准库。
   - `.env` 不入库，`.env.example` 敏感项留空，密钥扫描 0 命中。
   - `frontend/prototype/index.html` 保留作为视觉对照基准，不删除。

### 0.3 非目标

- 不做生产级多租户账号、登录鉴权、支付、云端部署编排。
- 不引入重型 UI 组件库（Ant Design / MUI / Element Plus / Tailwind 重型模板）或重型图表库（Plotly.js / Chart.js / ECharts 全量包），以免破坏 `SKILL.md` 的轻盈视觉与 `< 200KB gz` 首屏预算。
- 不在前端做地图 SDK 外链加载（离线环境必须 0 外网请求；位置可达圈与竞争供给用结构化数据 + SVG 可视化表达）。

---

## 1. 目标架构与技术栈

### 1.1 目录结构

```text
Restaurant_Investment_AI/
├── app.py                        # [W3 切换] 单命令启动入口（Uvicorn 托管 FastAPI + frontend/dist）
├── ria/
│   ├── api/                      # [新增] FastAPI REST 后端（只编排 ria.ui.flows / ria.ui.display / ria.*）
│   │   ├── __init__.py
│   │   ├── app.py                # FastAPI 实例、CORS(dev)、全局异常处理、路由挂载、SPA 静态文件托管
│   │   ├── deps.py               # 依赖注入（SessionStore、PlanService、配置读取）
│   │   ├── errors.py             # 统一错误映射（RiaValidationError→422、RiaNotFoundError→404、RiaUnavailableError→503）
│   │   ├── schemas.py            # Pydantic v2 请求/响应模型与统一序列化辅助（复用 ContractBase.to_dict / to_plain）
│   │   ├── session_store.py      # 轻量会话存储（内存 + 线程锁 + TTL 清理，保存 ConversationState + messages + last_turn）
│   │   └── routers/
│   │       ├── __init__.py
│   │       ├── meta.py           # /api/v1/health, /api/v1/meta
│   │       ├── dialogue.py       # /api/v1/sessions/*
│   │       ├── location.py       # /api/v1/location/*
│   │       ├── calc.py           # /api/v1/calc/*
│   │       ├── plans.py          # /api/v1/plans/* (含 versions / compare / actuals)
│   │       └── reports.py        # /api/v1/reports/*
│   ├── ui/
│   │   ├── __init__.py           # [W3 精简] 仅导出 flows 与 display（移除 Streamlit 视图）
│   │   ├── flows.py              # [保留] 纯 Python 业务编排（零 Streamlit 依赖）
│   │   └── display.py            # [保留] 纯 Python 中文展示/口径/格式化（零 Streamlit 依赖）
│   └── ...                       # contracts / agent / location / revenue / scenarios / calc / report / plans 不变
├── frontend/                     # [新增] 独立 Web 前端（React 19 + TypeScript 5 + Vite 6）
│   ├── prototype/index.html      # [保留] 已验收的静态视觉原型
│   ├── package.json
│   ├── vite.config.ts            # dev proxy /api -> 127.0.0.1:8000；build 输出 dist/
│   ├── tsconfig.json
│   ├── vitest.config.ts
│   ├── playwright.config.ts      # [W4] E2E + 视觉/动效验收
│   ├── index.html
│   ├── e2e/                      # [W4] Playwright 端到端与 SKILL.md §9 验收用例
│   └── src/
│       ├── main.tsx
│       ├── App.tsx               # 顶部 5 步导航 + 视图切换过渡 + 全局 Toast + 页脚
│       ├── styles/
│       │   ├── tokens.css        # 冻结 Design Tokens（精确同步原型）
│       │   └── global.css        # 基础排版、药丸体系、reveal、reduced-motion
│       ├── types/
│       │   └── api.ts            # 冻结前端 TS 契约（与 ria/api/schemas.py 一一对应）
│       ├── api/
│       │   └── client.ts         # 类型安全的 fetch 封装、中文错误解析、下载工具
│       ├── store/
│       │   └── workspace.tsx     # 跨 5 视图共享工作区状态（session/profile/site/snapshot/params/calc/report/ranking）
│       ├── hooks/                # useReveal / useCountUp / useDebounce / useReducedMotion / useScrollSpy
│       ├── utils/                # format.ts (¥千分位/区间/百分比/月份/来源标签)
│       ├── components/
│       │   ├── layout/           # TopNav / Footer / PageHeader
│       │   ├── ui/               # PillButton / Chip / Tag / Card / Collapsible / MetricCard / ProgressRing / RotatorPill / GlowBackdrop / DataTable / Banner / ToastProvider / EmptyState
│       │   ├── shared/           # ComparisonPanel / ProfileRulesTable / DecisionGateBanner / SourceList
│       │   └── charts/           # 11 个纯 SVG 动效中文图表组件
│       └── views/
│           ├── dialogue/         # 01 对话开户
│           ├── location/         # 02 点位与位置数据（含 P1-3 实地踩点）
│           ├── calc/             # 03 测算与方案对比（含 P0/P1/P2 全模块 + 批量筛选 + 对比）
│           ├── report/           # 04 报告（含目录 scroll-spy + 下载）
│           └── history/          # 05 版本历史（含 P2-3 投后实绩回填与四维归因）
└── tests/
    ├── api/                      # [W1 新增] FastAPI TestClient 契约与错误路径测试
    ├── e2e/                      # [W4 重写] Web API + Playwright 端到端测试
    └── acceptance/               # [W4 同步] 更新 UI/文档/P1/P2 验收断言
```

### 1.2 技术栈选型与理由

| 层 | 选型 | 理由 |
|---|---|---|
| Python API | **FastAPI + Uvicorn + Pydantic v2** | 轻量、原生 OpenAPI 契约、与 `ContractBase.to_dict()` 无缝衔接、内置 `StaticFiles` 托管 SPA、支持 `httpx`/`TestClient` 毫秒级 API 单测 |
| Web 前端 | **React 19 + TypeScript 5 + Vite 6** | 多 Agent 并发开发最稳（`tsc --noEmit` 静态契约检查）、Tree-shaking 后产物极小（目标首屏 JS < 100KB gz，远低于 SKILL.md 200KB 上限）、零运行时 Node 依赖 |
| 样式体系 | **纯 CSS Tokens + CSS Modules** | 100% 复刻已验收原型的光感与药丸体系，避免 UI 框架样式覆盖冲突与包体膨胀 |
| 图表引擎 | **自研类型化 SVG 图表套件（11 组件）** | 与亮底黑白+`#ff6a3d` 视觉 100% 融合；原生支持 `stroke-dashoffset` / `scaleX` / `scaleY` 进场绘制与 `prefers-reduced-motion`；交互悬浮 tooltip；零外链与重依赖 |
| 自动化测试 | **pytest + httpx（后端/API）+ Vitest（前端组件）+ Playwright（E2E/视觉/动效/无障碍）** | 替代已退役的 Streamlit `AppTest`，且补齐原 AppTest 测不到的真实浏览器下载、响应式、动效与 reduced-motion 验证 |

---

## 2. 设计系统与动效规范（冻结基准）

所有前端 Agent（`F3`–`F9`）**必须**以 [frontend/prototype/index.html](../../frontend/prototype/index.html) 与 [SKILL.md](../../SKILL.md) 为视觉唯一事实来源，禁止各视图私自发明色板、圆角、按钮样式或动效曲线。

### 2.1 冻结 Design Tokens（`frontend/src/styles/tokens.css`）

```css
:root {
  /* 色板：亮底 + 黑药丸 + 单一暖橙焦点 */
  --bg: #f7f7f8;
  --card: #ffffff;
  --surface-subtle: #fcfcfd;
  --surface-muted: #f4f4f6;
  --ink: #0a0a0b;
  --ink-2: #2a2a2e;
  --muted: #6d6d73;
  --faint: #a1a1a8;
  --line: rgba(10, 10, 11, .08);
  --line-2: rgba(10, 10, 11, .14);
  --accent: #ff6a3d;                /* 仅用于焦点框、阈值线、关键标点，绝不铺满大背景 */

  /* 语义色：低饱和底 + 高对比字（满足 WCAG ≥4.5:1） */
  --ok: #15803d;   --ok-bg: #e9f7ee;
  --warn: #b45309; --warn-bg: #fdf3e4;
  --bad: #c2410c;  --bad-bg: #fdece4;

  /* 形状与布局 */
  --radius-card: 24px;
  --radius-sm: 14px;
  --radius-pill: 999px;
  --maxw: 1180px;
  --nav-h: 64px;

  /* 字体 */
  --font-body: system-ui, -apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  --font-num: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
  --fs-hero: clamp(36px, 5.6vw, 72px);
  --fs-h2: clamp(22px, 2.4vw, 30px);
  --fs-body: 15px;

  /* 动效（慢而重、ease-out-expo、无弹跳） */
  --ease-out: cubic-bezier(.16, 1, .3, 1);
  --dur-fast: 240ms;
  --dur-view: 420ms;
  --dur-reveal: 720ms;
  --dur-chart: 1200ms;
  --dur-word: 2600ms;

  /* 阴影 */
  --shadow-card: 0 1px 2px rgba(10, 10, 11, .04), 0 8px 28px rgba(10, 10, 11, .05);
  --shadow-soft: 0 24px 80px rgba(10, 10, 11, .08);
}
```

### 2.2 相对 `SKILL.md` 的有意偏差（按 §11 第 4 条记录）

| 偏差项 | `SKILL.md` 原规则 | 本项目调整 | 原因 |
|---|---|---|---|
| 滚动叙事八幕 / 3D / WebGL | 适用于公开营销落地页 | 不做八幕叙事、不引入 three.js/shader/iframe | 本项目是高频交互的投资测算工具，信息密度与输入效率优先 |
| 留白比例 | ≥ 1/3 屏 | 首页对话入口保留大留白；工作台视图采用 20px 卡片间距 + 24px 内边距 | 避免测算/报告页过度拉长导致滚屏疲劳 |
| 色彩点缀 | `--accent: #2f7bff` | 采用 `--accent: #ff6a3d`（暖橙） | 更贴合餐饮行业温度，且仅用于焦点与阈值线，保持整体黑白高级感 |

### 2.3 五视图「一屏一主角」动效预算

严格遵守 `SKILL.md` 体验法则：每个视口同时只有 **1 个** 主角在动；只动 `transform` / `opacity` / `stroke-dashoffset`；无滚动劫持；`prefers-reduced-motion: reduce` 下全部静态立即可见。

| 视图 | 唯一动效主角（"哇"点） | 辅助微交互（克制 ≤400ms） |
|---|---|---|
| **01 对话开户** | 首屏呼吸光场 + 2.6s 换词药丸 → 提交后平滑收拢为左右工作区 | 槽位 pop-in 错峰（60ms）、确认绿环微闪、环形进度平滑推进、就绪后「生成方案」黑药丸脉冲提醒 |
| **02 点位与位置数据** | 24 小时客流折线 SVG 路径绘制（`stroke-dashoffset`） | 候选点选中高亮切换、人口分布/TGI 横条进场生长、实地踩点抽屉平滑展开、硬伤红线实时警示条 |
| **03 测算与方案对比** | 顶部 Sticky KPI 数值平滑过渡 + 累计净现金流/帕累托图 SVG 绘制 | 防抖重算时顶部微弱「测算更新中」状态点（绝不闪白或抖动布局）、三情景双向条形生长、抽屉式高级模块折叠 |
| **04 报告** | 左侧/顶部悬浮目录 Scroll-Spy 平滑指示 + 报告首段 KPI count-up | 章节卡片滚动 reveal（stagger 60ms）、复制/下载成功黑药丸 Toast |
| **05 版本历史** | 版本演化时间轴连线（展示 `parent_version_id` 回退谱系）+ P2-3 四维利润归因瀑布图逐阶生长 | 确认/应用/回退状态徽章过渡、实绩表行高亮新增、一键转参考店确认反馈 |

---

## 3. 冻结后端 API 契约（`/api/v1/*`）

> `F0` 在 `ria/api/schemas.py` 与 `frontend/src/types/api.ts` 中冻结以下契约；`F1`、`F2` 严格按此实现；`F5`–`F9` 严格按此消费。

### 3.1 统一约定

- **路径前缀**：`/api/v1`
- **编码与格式**：JSON UTF-8；日期时间 ISO-8601；金额统一数值（元），展示文案由前端 `format.ts` 或接口附带的 `display` 字段渲染。
- **统一错误体**（非 2xx 时返回）：
  ```json
  {
    "error": {
      "code": "VALIDATION_ERROR | NOT_FOUND | UNAVAILABLE | CONFIRMATION_REQUIRED | DUPLICATE_RECORD | INTERNAL_ERROR",
      "message": "面向用户的中文错误提示（直接透出 RiaValidationError 等中文文案）",
      "hint": "可选：恢复建议（例如 MCP 不可用时提示切回 mock）",
      "field": "可选：出错字段名"
    }
  }
  ```
- **状态码映射**：
  - `RiaValidationError` → `422 Unprocessable Entity`
  - `RiaNotFoundError` → `404 Not Found`
  - `RiaUnavailableError` → `503 Service Unavailable`（`code: "UNAVAILABLE"`, `hint: "可切换为示例数据（mock，离线）继续体验"`）
  - 未确认版本尝试 `apply` → `409 Conflict`（`code: "CONFIRMATION_REQUIRED"`）
  - 重复录入同月实绩（`replace=False`）→ `409 Conflict`（`code: "DUPLICATE_RECORD"`）

### 3.2 接口清单

#### A. 系统与元数据（`routers/meta.py` — `F1`）

| 方法与路径 | 说明 | 核心返回字段 |
|---|---|---|
| `GET /api/v1/health` | 健康检查（供 `smoke.sh` 与 Playwright 启动探测） | `{ status: "ok", version, provider_mode, llm_mode }` |
| `GET /api/v1/meta` | 全局元数据与固定合规文案（前端启动拉取一次） | `{ default_provider_mode, default_month, llm_mode_text, demo_sentence, badges: { mock, live, index_note, disclaimer }, cost_param_groups, param_field_meta, store_type_options, depreciable_key_labels, templates, field_audit_rules, contract_defaults, contract_rules, channel_defaults_sample }` |

#### B. 对话开户与确认门禁（`routers/dialogue.py` — `F1`）

| 方法与路径 | 请求体 | 核心返回字段 |
|---|---|---|
| `POST /api/v1/sessions` | `{}`（可选 `profile_hint`） | `SessionSnapshot`（含 `session_id`, `llm_mode_text`, `messages[]`, `slots[]` 按 `SLOT_ORDER` 有序含 `field_id/label/value/display_value/status/source`, `pending_fields[]`, `next_question`, `key_progress: { confirmed, total }`, `can_generate`, `last_turn_note`） |
| `GET /api/v1/sessions/{session_id}` | — | `SessionSnapshot` |
| `POST /api/v1/sessions/{session_id}/messages` | `{ text: string }` | `{ session: SessionSnapshot, turn: { reply, updated_fields[], inferred_fields[], llm_note } }` |
| `POST /api/v1/sessions/{session_id}/slots/{field_id}/confirm` | `{ new_value?: any }` | `SessionSnapshot`（调用 `flows.confirm_slot`；编辑值非法时 `422` 中文报错） |
| `POST /api/v1/sessions/{session_id}/slots/{field_id}/reject` | `{}` | `SessionSnapshot`（调用 `flows.reject_slot`） |
| `POST /api/v1/sessions/{session_id}/suggest-defaults` | `{}` | `SessionSnapshot`（调用 `flows.suggest_slot_defaults`，均为 `ai_inferred_unconfirmed`） |
| `POST /api/v1/sessions/{session_id}/reset` | `{}` | `SessionSnapshot`（清空对话与槽位） |
| `POST /api/v1/sessions/{session_id}/generate-plan` | `{}` | `GeneratedPlanPayload`（调用 `flows.generate_plan_payload`：`{ plan_name, profile, params, assumptions[], sites[], confirmations[], pending_fields[] }` — 严格遵守确认门禁） |
| `POST /api/v1/sessions/quick-default` | `{}` | `GeneratedPlanPayload`（调用 `flows.quick_default_plan`，用于跳过对话快速体验） |

#### C. 点位与位置数据 + P1-3 实地踩点（`routers/location.py` — `F1`）

| 方法与路径 | 请求体 / 参数 | 核心返回字段 |
|---|---|---|
| `GET /api/v1/location/samples` | — | `{ sites: SiteSpec[] }`（调用 `flows.load_sample_candidates`） |
| `POST /api/v1/location/resolve` | `{ query, city?, store_type?, mode?: "mock"\|"mcp" }` | `{ sites: SiteSpec[], mode, mode_label }`（MCP 不可用返回 `503` + 中文切回提示） |
| `POST /api/v1/location/snapshot` | `{ site: SiteSpec, month?: "YYYYMM", mode?: "mock"\|"mcp", field_audit?: object }` | `{ snapshot: SiteSnapshot, display: { badge, index_note, demographics, daily_traffic, hourly_traffic, competition, reach, sources }, field_audit_preview?: object }` |
| `POST /api/v1/location/field-audit/preview` | `{ raw_audit: object, profile?: UserProfile, snapshot?: SiteSnapshot, store_type?: string, params?: CostParams }` | `{ normalized_audit, preview, snapshot_with_audit?, params_with_audit? }` |

#### D. 测算、场景模板、P0/P1/P2 决策分析与批量筛选（`routers/calc.py` — `F2`）

| 方法与路径 | 请求体 | 核心返回字段 |
|---|---|---|
| `GET /api/v1/calc/templates` | — | `{ templates: [{ key, label, description, summary_rows }] }` |
| `POST /api/v1/calc/apply-template` | `{ template_key, profile, base_params? }` | `{ params: CostParams, template_label, detail, assumptions[], summary_rows }` |
| `POST /api/v1/calc/channel-defaults` | `{ profile, store_type? }` | `{ defaults: ChannelDefaults }` |
| `POST /api/v1/calc/evaluate` | `{ profile, params, snapshot?, reference_store?, use_peer?: bool, field_audit?, franchise_claim?, channel_model?, seasonality?, lease_contract?, franchise_contract?, defaults_confirmed?: bool, pending_fields?: string[], include_monte_carlo?: bool, include_cashflow?: bool, include_lifecycle?: bool }` | `{ effective_params, revenue?, peer_pairs?, profile_rules, calc, decision_support, monte_carlo?, cashflow_timeline?, lifecycle?, hints[], warnings[], validation_error? }`（注意：即使 `revenue` 或 `mc`/`lifecycle` 失败也不静默吞错，结构化返回局部告警；参数校验失败返回 `422` 中文报错） |
| `POST /api/v1/calc/screen` | `{ sites: SiteSpec[], profile, params, month?, mode?, snapshot_cache?: Record<string, SiteSnapshot>, reference_store?, field_audit? }` | `{ ranking: SiteRankingResult, evaluated_count, warnings[] }`（调用 `flows.screen_sites`，支持 2–10 个候选点，复用缓存不额外消耗积分） |

#### E. 方案版本库、对比与 P2-3 投后实绩（`routers/plans.py` — `F2`）

| 方法与路径 | 请求体 / 参数 | 核心返回字段 |
|---|---|---|
| `GET /api/v1/plans` | — | `{ plans: [{ plan_id, name, created_at, updated_at, version_count, latest_version_summary }], all_versions: [{ plan_id, plan_name, version: PlanVersionSummary }] }` |
| `GET /api/v1/plans/{plan_id}/versions` | — | `{ plan, versions: PlanVersionSummary[] }` |
| `GET /api/v1/versions/{version_id}` | — | `{ version: PlanVersion, parent_chain: PlanVersionSummary[], actuals: StoreActual[], actuals_review?: ActualsReviewResult }` |
| `POST /api/v1/versions` | `{ plan_id?, plan_name, label, confirmed?: bool, profile, params, site?, candidate_sites?, snapshot?, revenue?, calc?, assumptions?, confirmations?, pending_fields?, site_ranking?, actuals_review? }` | `{ plan_id, version: PlanVersion }` |
| `POST /api/v1/versions/{version_id}/confirm` | `{}` | `{ version: PlanVersion }` |
| `POST /api/v1/versions/{version_id}/apply` | `{}` | `{ version: PlanVersion }`（未确认返回 `409` 中文拒绝提示） |
| `POST /api/v1/versions/{version_id}/rollback` | `{ label? }` | `{ version: PlanVersion }`（生成新版本，`parent_version_id` 指向来源，不改写历史） |
| `POST /api/v1/versions/compare` | `{ version_ids: string[] }`（2–3 个） | `{ comparison: ComparisonResult, table: { headers, rows } }` |
| `GET /api/v1/versions/{version_id}/actuals` | `?confirmed_empirical=false` | `{ actuals: StoreActual[], review?: ActualsReviewResult }` |
| `POST /api/v1/versions/{version_id}/actuals` | `{ month, operating_days, actual_daily_customers, actual_aov, actual_monthly_revenue, actual_monthly_total_cost, actual_monthly_net_profit, actual_fixed_cost?, actual_material_cost?, actual_delivery_share?, notes?, replace?: bool }` | `{ actual, actuals[], review }`（同月未设 `replace=true` 返回 `409`） |
| `DELETE /api/v1/versions/{version_id}/actuals/{actual_id}` | — | `{ deleted: true, actuals[], review? }` |
| `POST /api/v1/versions/{version_id}/actuals/to-reference-store` | `{}` | `{ reference_store: ReferenceStore }`（供前端一键写入工作区参考店并跳转测算页校准） |

#### F. 中文投资分析报告（`routers/reports.py` — `F2`）

| 方法与路径 | 请求体 | 核心返回字段 |
|---|---|---|
| `POST /api/v1/reports/build` | `{ version_id?: string, current_payload?: object, include_compare?: bool, comparison?: ComparisonResult, site_ranking?: object, confirmed_empirical?: bool }` | `{ report: ReportData, filename: string, markdown: string, source_label, calibration, defaults_used, key_metrics_rows }` |
| `POST /api/v1/reports/download` | 同上（或 `{ filename, markdown }`） | `text/markdown; charset=utf-8` 附件流，`Content-Disposition: attachment; filename*=UTF-8''...` |

---

## 4. 前端工作区状态与 5 视图功能完整对齐矩阵

### 4.1 跨视图共享工作区状态（`frontend/src/store/workspace.tsx`）

对应原 `ria/ui/widgets.py` 中的 `ria_*` 会话键，以清晰 React Context + `useReducer` 管理，支持跨 5 视图无缝流转（页面刷新前完整保留；`session_id` 可写入 `sessionStorage` 便于热恢复）：

- `activeView`: `"dialogue" | "location" | "calc" | "report" | "history"`
- `meta`: `/api/v1/meta` 启动元数据
- `providerMode`: `"mock" | "mcp"`、`dataMonth`: `"YYYYMM"`
- `session`: `SessionSnapshot | null`（对话状态）
- `generated`: `boolean`、`planId`: `string | null`、`planName`: `string`
- `profile`: `UserProfile | null`、`params`: `CostParams | null`、`defaultsConfirmed`: `boolean`
- `assumptions[]`、`confirmations[]`、`pendingFields[]`
- `template`: `{ key, label, detail, assumptions } | null`
- `candidates: SiteSpec[]`、`savedSites: SiteSpec[]`、`currentSite: SiteSpec | null`
- `snapshot: SiteSnapshot | null`、`snapshotCache: Record<string, SiteSnapshot>`、`fieldAudit: Record<string, any> | null`
- `calcOptions`: `{ useRef, referenceStore, usePeer, franchiseClaim, channelModel, seasonality, leaseContract, franchiseContract }`
- `evalResult`: `CalcEvaluateResponse | null`（含 `revenue`、`profile_rules`、`calc`、`decision_support`、`monte_carlo`、`cashflow_timeline`、`lifecycle`）
- `siteRanking`: `SiteRankingResult | null`
- `compareResult`: `ComparisonResult | null`
- `reportState`: `{ report, filename, markdown, sourceLabel, calibration, defaultsUsed } | null`

### 4.2 5 视图功能对齐清单（确保 0 功能遗漏 + 体验大幅提效）

| 视图 | 必须涵盖的原 Streamlit 全部功能（含 P0/P1/P2） | 新前端交互与效率升级 |
|---|---|---|
| **01 对话开户** (`views/dialogue`) | 抽取模式提示（规则/LLM）；自然语言对话；填入示例原句；采用默认建议；清空对话；待确认假设卡片（确认 / 修改后确认 / 拒绝）；全部槽位卡片（已确认/待确认/缺失 + 来源）；确认门禁提示；生成方案；快速体验示例方案 | 完整落地原型交互：Hero 换词+呼吸光场 → 发送后平滑收拢进入双栏工作台；快捷回复芯片；10 项关键信息环形进度；确认后即可触发即时预览或一键前往点位/测算页；快捷键 `/`、`Enter`、`Ctrl/⌘+Enter` |
| **02 点位与位置数据** (`views/location`) | 数据源切换（mock / 实时 MCP）；统计月份 `YYYYMM`；解析候选点位（关键词/城市/店型过滤）；载入内置示例候选点；MCP 报错重试 & 一键切回 mock；候选点位列表（设为当前点位 / 加入候选列表）；查询位置数据；位置快照（mock 徽标 + `指数不是人数/月均非实时`）；客群画像（年龄/性别/消费/餐饮消费/餐饮偏好/TGI）；日型客流 & 小时客流；竞争供给（含商场分区口径提示）；可达圈覆盖（walk/bike/drive）；数据来源表；**P1-3 实地踩点回填**（物业红线核查 + 4 项微观曝光评分 + 过路漏斗/竞品小票实测客流 + 实时预览 + 保存/清空） | 清晰两步条（选点 → 看数）；画像/客流/竞争采用柔和分段 Tab，避免超长纵向滚动；24h 客流折线 SVG 绘制 + TGI 双向基准条；实地踩点改为精致可折叠卡片，出现不可整改硬伤立即弹出 🔴 红线拦截预览 |
| **03 测算与方案对比** (`views/calc`) | 无方案空态引导（去对话 / 快速默认方案）；场景模板（商场店/社区店套用与要点）；成本参数来源核对（`defaults_used` 开关与警告）；按 `COST_PARAM_GROUPS` 分组的参数表单（全部字段自动重算 + 校验提示）；**P0-4** 招商口径核验表单与对照；**P0-1** 参考店校准 & 多点位横向相对校准（`estimate_batch`）；**P0** 位置特征诊断（密度/消费/匹配/时段/价格带/竞争供需）与营收区间；**P1-1** 双渠道/产能上限/淡旺季设置与时间轴图；**P1-2** 蒙特卡洛概率指标与 3 张分布直方图；**P2-2** 租约与加盟合同生命周期表单与 NPV/IRR/覆盖比/空烧面板；画像规则适配表；核心 KPI + 成本明细 + 三情景 + 多因素敏感性 + 龙卷风图 + 测算来源；**P0-4** 三层决策门禁 + 逆向底线（最高可承受租金/降租幅/最低日客流/安全边际/低谷存活月）；**P2-1** 多候选点位一键批量筛选（2–10 点，排名表 + 帕累托散点 + TOP3 雷达 + 踩点优先级 + 谈判筹码）；保存为新版本（标签 + 即时确认）；多方案对比（2–3 版本） | **顶部 Sticky KPI 实时条**（初始投入 / 月净利 / 回本 / 保本日客流 / 门禁状态）随参数防抖重算平滑刷新；主区域用 4 个清爽子 Tab（`核心测算` / `深度压力与合同` / `多点位筛选` / `保存与对比`），把原 1,859 行巨屏化繁为简；参数表单默认只展开「基础信息」，其余按需折叠；高级 P0/P1/P2 开关清晰标明「默认关闭，不改基线」 |
| **04 报告** (`views/report`) | 来源选择（当前测算未保存 / 任意已保存版本）；附带多方案对比勾选项；生成报告；报告徽标（mock / 校准状态 / 示例默认值 / 免责声明 / 指数口径）；中文文件名 Markdown 下载（`开店投资分析报告_<点位>_YYYY-MM-DD.md`）；全部结构化章节（关键指标、风险清单、三层门禁、逆向底线、招商核验、蒙特卡洛、双渠道、实地踩点、淡旺季现金流、租约生命周期、多点位筛选与帕累托、投后实绩复盘、最值得先核实的三件事、数据来源附录、假设清单、画像规则适配记录、Markdown 全文预览、免责声明） | 沉浸式文档排版 + **左侧悬浮章节目录（Scroll-Spy）**，长报告一秒定位；一键「下载 Markdown」+ 一键「复制全文」；附录类长表格（数据来源/假设/规则/Markdown 原文）支持折叠，阅读轻量不压迫 |
| **05 版本历史** (`views/history`) | 从当前测算快速保存新版本；方案列表 & 版本列表；版本操作（确认 / 确认后应用 + 未确认中文拒绝拦截 / 回退生成新版本保留历史）；版本详情（含 `parent_version_id` 谱系、画像/点位/参数/测算/规则/确认记录）；**P2-3 投后实绩回填与预测复盘**（月度实绩表单录入 + 覆盖开关 + 实绩列表与删除 + 预测 vs 实绩与四维利润偏差归因表 + 归因瀑布图 + 经验贝叶斯校准建议与显式确认门禁 + 一键「实绩转我的真实参考店」）；跨版本对比（2–3 版本） | 版本列表采用清晰的**谱系时间轴卡片**（状态徽章 + 回退来源标签）；四维归因配套动效 SVG 瀑布图一眼看懂「盈亏差在哪」；一键转参考店后可直接带参数跳转测算页触发最高优先级校准 |

---

## 5. 并行开发波次与任务卡（`W0` → `W4`，`F0`–`F11`）

### 5.1 波次总览与并发约束

| 波次 | 任务 ID | 最大并发 | 职责摘要 | 退出门禁 |
|---|---|---|---|---|
| **W0** | `F0`（Lead） | 1 | 冻结 API 契约 + 前端工程骨架 + Design Tokens + 路由/视图桩文件 + 过渡期依赖 | **G0**：`uv sync` + `npm ci` + `tsc` + `vite build` 绿；`/api/v1/health` 200；既有 `pytest` 仍全绿 |
| **W1** | `F1`, `F2`, `F3`, `F4` | 4 | 后端 6 个 Router + API 测试；前端 Design System + 11 个 SVG 图表套件 | **G1**：`pytest tests/api` 全绿；`npm run typecheck && npm run test && npm run build` 全绿；0 文件冲突 |
| **W2** | `F5`, `F6`, `F7`, `F8`, `F9` | 5 | 5 个业务视图完全并发落地（对话、点位、测算、报告、历史），直接接入真实 API | **G2**：`npm run typecheck && npm run test && npm run build` 全绿；5 视图离线联调跑通 |
| **W3** | `F10` | 1 | 切换 `app.py` 入口、退役 Streamlit/Pandas/Plotly 与旧视图/旧 AppTest、锁定最终依赖 | **G3**：仓内零 Streamlit 生产依赖与视图残留；`pytest tests/unit tests/integration tests/api tests/ui/test_ui_helpers.py` 全绿；`main.py` 基线 0 漂移 |
| **W4** | `F11` | 1 | 重写 E2E 与 UI 验收（Playwright）、执行 SKILL.md §9 视觉/动效/移动/reduced-motion 门禁、更新 `smoke.sh` 与全套文档 | **G4**：`bash scripts/smoke.sh` 全步骤 PASS；全量 `pytest` 全绿；Playwright E2E + 视觉/动效门禁全绿 |

> **关键防冲突设计**：`F0` 在 W0 创建好 `ria/api/routers/{meta,dialogue,location,calc,plans,reports}.py` 的空 `APIRouter` 桩并挂载进 `ria/api/app.py`，同时在前端创建好 `frontend/src/views/{dialogue,location,calc,report,history}/index.tsx` 与 `components/layout/{TopNav,Footer}.tsx`、`components/ui/ToastProvider.tsx` 的带签名桩文件并接入 `App.tsx`。因此 **W1 的 4 个 Agent 和 W2 的 5 个 Agent 之间不存在任何共享文件写冲突**。

### 5.2 详细任务卡（`F0`–`F11`）

#### `F0`（`foundation-contracts`，Wave W0，Lead 执行）
- **独占修改范围**：
  - `pyproject.toml`、`requirements.txt`、`requirements-dev.txt`、`uv.lock`（W0 仅新增 `fastapi`、`uvicorn`、`pydantic` 到运行依赖与 `httpx` 到 dev，**暂保留** `streamlit`/`pandas`/`plotly` 以保证 W0–W2 既有 `pytest` 持续全绿）
  - `ria/api/__init__.py`、`ria/api/app.py`、`ria/api/deps.py`、`ria/api/errors.py`、`ria/api/schemas.py`、`ria/api/session_store.py`、`ria/api/routers/__init__.py` 及 6 个 router 桩文件
  - `tests/api/__init__.py`、`tests/api/conftest.py`
  - `frontend/package.json`、`frontend/package-lock.json`、`frontend/vite.config.ts`、`frontend/tsconfig.json`、`frontend/tsconfig.app.json`、`frontend/vitest.config.ts`、`frontend/index.html`
  - `frontend/src/main.tsx`、`frontend/src/App.tsx`、`frontend/src/styles/tokens.css`、`frontend/src/styles/global.css`、`frontend/src/types/api.ts`、`frontend/src/api/client.ts`、`frontend/src/store/workspace.tsx`
  - 桩文件：`frontend/src/components/layout/{TopNav,Footer}.tsx`、`frontend/src/components/ui/ToastProvider.tsx`、`frontend/src/views/{dialogue,location,calc,report,history}/index.tsx`
  - `docs/notes/F0.md`
- **验收要点**：
  - `uv lock && uv sync --frozen` 成功；三处依赖镜像一致；不引入 `numpy`/`scipy`/`statsmodels`。
  - `ria/api/app.py` 正确注册 6 个 router、全局异常处理（映射 §3.1）、`GET /api/v1/health` 返回 200、存在 `frontend/dist/` 时挂载 SPA 静态资源与 fallback。
  - `frontend/` `npm ci && npm run typecheck && npm run build` 零错；`tokens.css` 与 `frontend/prototype/index.html` token 完全对齐。
  - 既有 `pytest -q` 全绿、`ria/contracts.py` 0 改动。

#### `F1`（`api-dialogue-location`，Wave W1，依赖 `F0`）
- **独占修改范围**：
  - `ria/api/routers/meta.py`、`ria/api/routers/dialogue.py`、`ria/api/routers/location.py`
  - `tests/api/test_api_meta.py`、`tests/api/test_api_dialogue.py`、`tests/api/test_api_location.py`
  - `docs/notes/F1.md`
- **核心交付**：
  - 实现 §3.2 A/B/C 全部端点，全部编排 `ria.ui.flows` 与 `ria.ui.display`（绝不写财务公式、不直连 SQLite、不发真实外网请求）。
  - `dialogue` 路由完整覆盖：规则/LLM 模式文案、消息追加、槽位状态与来源、`confirm`/`edit-confirm`/`reject`、`suggest-defaults`、确认门禁 `generate-plan`、`quick-default`。
  - `location` 路由完整覆盖：内置示例点、`resolve`、`snapshot`（返回结构化 `display` 供前端图表与表格渲染，含 `MOCK_BADGE`/`INDEX_NOTE`/人口分布/TGI/日型/小时/竞争/可达圈/来源）、MCP 不可用 `503` 中文提示、P1-3 `field-audit/preview`。
- **验证**：`uv run python -m pytest tests/api/test_api_meta.py tests/api/test_api_dialogue.py tests/api/test_api_location.py -q` 全绿（覆盖正常与非法输入/404/422/503）。

#### `F2`（`api-calc-plans-reports`，Wave W1，依赖 `F0`）
- **独占修改范围**：
  - `ria/api/routers/calc.py`、`ria/api/routers/plans.py`、`ria/api/routers/reports.py`
  - `tests/api/test_api_calc.py`、`tests/api/test_api_plans.py`、`tests/api/test_api_reports.py`
  - `docs/notes/F2.md`
- **核心交付**：
  - 实现 §3.2 D/E/F 全部端点，复用 `ria.ui.flows`、`ria.ui.display`、`ria.calc.compute`、`ria.report.builder.to_markdown`、`PlanService`（通过 `flows.plan_service()`，绝不直接 `sqlite3.connect`）。
  - `calc/evaluate` 严格遵守 `views_calc.py` 的 R4 口径（计算用不带 calc 的规则 `apply_rules`，展示/记录用带 calc 的规则 `apply_rules_with_calc`），并在同一响应返回 P0/P1/P2 全部衍生诊断（`decision_support`、`monte_carlo`、`cashflow_timeline`、`lifecycle`），且未启用 P1/P2 开关时保持与 P0 基线逐位一致。
  - `plans` 路由完整覆盖：保存版本、列表、详情与 `parent_chain`、确认、应用（未确认返回 `409` 中文拦截）、回退生成新版本、2–3 版本对比、P2-3 `actuals` 录入/覆盖/查/删、四维归因与经验贝叶斯（默认 `confirmed_empirical=False`）、一键转 `ReferenceStore`。
  - `reports` 路由覆盖：基于当前测算或已保存版本构建报告、保留 `is_mock`/`defaults_used`/`calibration` 标注、中文文件名 RFC 5987 下载响应头、报告正文 `FORBIDDEN_ABSOLUTE_WORDS` 0 命中。
- **验证**：`uv run python -m pytest tests/api/test_api_calc.py tests/api/test_api_plans.py tests/api/test_api_reports.py -q` 全绿（全部使用 `tmp_path` 隔离 DB，不污染 `data/`）。

#### `F3`（`fe-design-system`，Wave W1，依赖 `F0`）
- **独占修改范围**：
  - `frontend/src/components/layout/**`
  - `frontend/src/components/ui/**`
  - `frontend/src/components/shared/**`
  - `frontend/src/hooks/**`
  - `frontend/src/utils/**`
  - `frontend/src/__tests__/ui/**`
  - `docs/notes/F3.md`
- **核心交付**：
  - 100% 复刻 [frontend/prototype/index.html](../../frontend/prototype/index.html) 视觉语言的基础组件：`TopNav`（毛玻璃滚动态 + 5 步药丸导航 + mock/live 徽标 + 快捷报告 CTA）、`Footer`（合规页脚）、`PillButton`、`Chip`、`Tag`、`Card`、`Collapsible`（平滑折叠抽屉）、`MetricCard`（`useCountUp` 跳数 + tabular nums）、`ProgressRing`、`RotatorPill`（2.6s 轮换 + `document.hidden` 暂停）、`GlowBackdrop`（极淡慢飘光场）、`DataTable`、`Banner`、`ToastProvider`、`EmptyState`。
  - 跨视图复用业务展示组件：`ComparisonPanel`（并排表 + 较基准差值 + highlights + warnings）、`ProfileRulesTable`、`DecisionGateBanner`（三层门禁红/黄/蓝分层卡）、`SourceList`（数据来源表，标注 `mock`/`tool`/`month`）。
  - Hooks 与工具：`useReveal`、`useCountUp`、`useDebounce`、`useReducedMotion`、`useScrollSpy`、`format.ts`（统一 `¥` 千分位、区间、人数、月份、百分比、来源标签）。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/ui` 全绿；所有组件具备键盘可操作与 `prefers-reduced-motion` 降级。

#### `F4`（`fe-charts-kit`，Wave W1，依赖 `F0`）
- **独占修改范围**：
  - `frontend/src/components/charts/**`
  - `frontend/src/__tests__/charts/**`
  - `docs/notes/F4.md`
- **核心交付**：
  - 实现 11 个纯 SVG、类型化、全中文、带交互悬浮 Tooltip 与进场绘制动效的图表组件（统一导出自 `frontend/src/components/charts/index.ts`）：
    1. `CashflowTimelineChart`（累计净现金流 + 爬坡/淡旺季折线 + 阈值虚线 + 回正圆点标注）
    2. `ScenarioBarChart`（悲观/中性/乐观双向零轴条形）
    3. `HourlyTrafficChart`（24 小时月均客流指数折线 + 峰值标注）
    4. `DailyTrafficChart`（工作日/周末/节假日柱状对比）
    5. `DistributionBarChart`（通用横向占比条：年龄/性别/消费水平/餐饮消费/餐饮偏好）
    6. `TgiChart`（以 TGI=100 为基准线的双向偏离条）
    7. `TornadoChart`（多因素敏感性龙卷风图：月净利 / 回本周期）
    8. `MonteCarloHistChart`（蒙特卡洛分布直方图 + P10/P50/P90 + 0/阈值参考线）
    9. `ParetoScatterChart`（P2-1 多点位帕累托前沿散点图，标注 ★ 前沿点与门禁色）
    10. `RankingRadarChart`（P2-1 TOP3 候选点四维评分雷达图）
    11. `WaterfallChart`（P2-3 投后实绩四维利润偏差归因瀑布图）
  - 统一规范：亮底配色（主线 `#0a0a0b`、次线 `#9ca3af`、警示/负向 `#c2410c`、正向 `#15803d`、阈值虚线 `#ff6a3d`）；每个图表带 `role="img"` + 中文 `aria-label`；空数据优雅降级为空态提示；`prefers-reduced-motion` 下无延迟直接显示终态。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/charts` 全绿（覆盖正常数据、空数据、负利润/全零边界）。

#### `F5`（`fe-view-dialogue`，Wave W2，依赖 `F1`, `F3`）
- **独占修改范围**：`frontend/src/views/dialogue/**`、`frontend/src/__tests__/views/dialogue.test.tsx`、`docs/notes/F5.md`
- **核心交付**：
  - 将已验收原型 [frontend/prototype/index.html](../../frontend/prototype/index.html) 完整 React 化并对接 `/api/v1/sessions/*` 与 `/api/v1/calc/evaluate`：
    - 首屏：呼吸光场 + 换词药丸标题 + 命令 Dock（`/` 聚焦、`Enter` 发送）+ 3 个示例原句芯片 + 5 步流程预览。
    - 发送后平滑过渡至双栏工作区：左侧实时对话流（含规则/LLM 抽取模式标识、快捷回复芯片、「采用默认建议」、「清空对话」）；右侧需求画像卡（环形完成度 + 10 项关键槽位 + 可选附加槽位 + AI 推断琥珀色待确认卡片，支持「确认」/「编辑后确认」/「拒绝」+ 确认门禁条）。
    - 生成方案后写入 `workspace`，可原地展开精简测算快览卡（4 个 count-up KPI + 结论卡），并一键前往 `02 点位数据` 或 `03 测算对比`；同时提供「使用示例默认方案（快速体验）」入口。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/views/dialogue.test.tsx` 全绿。

#### `F6`（`fe-view-location`，Wave W2，依赖 `F1`, `F3`, `F4`）
- **独占修改范围**：`frontend/src/views/location/**`、`frontend/src/__tests__/views/location.test.tsx`、`docs/notes/F6.md`
- **核心交付**：
  - 对接 `/api/v1/location/*`，完整覆盖 §4.2 中 `02 点位与位置数据` 全部功能：
    - 顶栏控制条：数据源切换（`示例数据（mock，离线）` / `实时 MCP（需凭证）`）、统计月份输入（`YYYYMM` 校验）、关键词/城市/店型筛选、「解析候选点位」黑药丸按钮、「载入内置示例候选点」白药丸按钮。
    - MCP 不可用错误处理：展示中文错误与「重试」/「一键切回示例数据（mock）」操作。
    - 候选点位卡片池：「设为当前点位」、「加入候选列表（供 P2-1 批量筛选）」、「查询位置数据」。
    - 位置快照洞察区：显眼透出 `MOCK_BADGE`/`LIVE_BADGE` 与 `INDEX_NOTE`；分段 Tab 展示 `客群画像`（年龄/性别/消费/餐饮消费/餐饮偏好/TGI 图表）、`客流特征`（日型柱图 + 24h 折线绘制）、`竞争与可达圈`（含「点位数量可能包含同一商场分区」提示 + walk/bike/drive 表格）、可折叠 `数据来源` 表。
    - **P1-3 实地踩点回填**抽屉：物业硬件核查（不可整改硬伤实时红线警告 `PROPERTY_COMPLIANCE_BLOCK`）、4 项微观曝光 1–5 评分、过路客流漏斗/竞品小票对标输入、保存应用至快照与清空操作。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/views/location.test.tsx` 全绿。

#### `F7`（`fe-view-calc`，Wave W2，依赖 `F2`, `F3`, `F4`）
- **独占修改范围**：`frontend/src/views/calc/**`、`frontend/src/__tests__/views/calc.test.tsx`、`docs/notes/F7.md`
- **核心交付**：
  - 对接 `/api/v1/calc/*` 与 `/api/v1/plans/*`，完整覆盖 §4.2 中 `03 测算与方案对比` 全部功能，并以**简约高效**的信息架构组织：
    - 无方案空态：提供「前往对话开户」与「使用示例默认方案（快速体验）」。
    - **顶部 Sticky KPI 实时条**：初始投入、月净利（中性）、静态/累计回本、保本日客流、三层门禁状态徽章；任意参数编辑经 300ms 防抖自动调用 `/api/v1/calc/evaluate` 刷新，无闪烁。
    - 4 个子 Tab 清晰分层：
      1. **参数与核心测算**：场景模板（商场店/社区店一键套用 + 要点抽屉）、成本参数来源核对开关（`defaults_used` 警告/确认）、按 `COST_PARAM_GROUPS` 分组折叠的参数表单（`基础信息` 默认展开）、位置驱动营收区间 + 参考店校准抽屉 + 多点位横向相对校准开关（P0-1）、三层决策门禁 & 逆向底线卡（P0-4）、招商口径核验抽屉（P0-4）、核心 P&L/成本明细/三情景条形/多因素敏感性与龙卷风图/累计现金流图/画像规则与来源折叠区。
      2. **概率压力与合同（P1 + P2-2）**：双渠道堂食外卖/产能上限/淡旺季开关与参数、蒙特卡洛概率 KPI 与 3 张分布直方图、淡旺季现金流时间轴图；租约与加盟合同生命周期开关与表单、NPV/IRR/租期覆盖比/开业前空烧/峰值资金需求卡片。
      3. **多点位批量筛选（P2-1）**：勾选 2–10 个候选点 → 一键运行 `/api/v1/calc/screen` → 门禁优先排名表 + `ParetoScatterChart` + `RankingRadarChart` + 实地踩点优先级清单 + 谈判筹码卡片。
      4. **保存与多方案对比**：保存为新版本（版本标签 + 保存即确认选项）+ 勾选 2–3 个已保存版本生成对比（复用 `ComparisonPanel`）+ 下一步前往「04 报告」。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/views/calc.test.tsx` 全绿。

#### `F8`（`fe-view-report`，Wave W2，依赖 `F2`, `F3`, `F4`）
- **独占修改范围**：`frontend/src/views/report/**`、`frontend/src/__tests__/views/report.test.tsx`、`docs/notes/F8.md`
- **核心交付**：
  - 对接 `/api/v1/reports/*` 与 `/api/v1/plans`，完整覆盖 §4.2 中 `04 报告` 全部功能：
    - 顶栏生成条：选择来源（`当前测算（未保存）` 或任意已保存版本）、开关「附带多方案对比」、「生成报告」黑药丸按钮。
    - 报告动作栏：「下载 Markdown 报告」（真实触发带中文文件名的下载，正则 `开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md`）、「复制 Markdown」、来源/mock/校准/示例默认值徽标与固定合规提示条（`DISCLAIMER_BANNER` + `INDEX_NOTE`）。
    - **左侧悬浮目录（Scroll-Spy）+ 右侧结构化阅读区**：完整渲染报告全部章节（关键指标、风险清单、三层门禁、逆向底线、招商核验、概率压力测试、双渠道、实地踩点、淡旺季现金流、租约生命周期、多点位筛选与帕累托、投后实绩复盘、最值得先核实的三件事、数据来源附录、假设清单、画像规则适配记录、可折叠 Markdown 原文、免责声明）。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/views/report.test.tsx` 全绿。

#### `F9`（`fe-view-history`，Wave W2，依赖 `F2`, `F3`, `F4`）
- **独占修改范围**：`frontend/src/views/history/**`、`frontend/src/__tests__/views/history.test.tsx`、`docs/notes/F9.md`
- **核心交付**：
  - 对接 `/api/v1/plans/*`，完整覆盖 §4.2 中 `05 版本历史` 全部功能：
    - 顶部折叠抽屉：从当前测算快速保存为新版本。
    - 左侧方案选择 + **版本谱系时间轴列表**（清晰标出版本号、标签、`草稿/已确认/已应用` 状态徽章、`parent_version_id` 回退来源与关键摘要）。
    - 右侧版本操作与详情：「确认该版本」、「确认后应用该版本」（未确认时完整展示后端 `409` 中文拒绝原因，绝不放行）、「回退到该版本（生成新版本）」；展开展示版本完整快照详情。
    - **P2-3 投后实绩回填与预测复盘**：可折叠月度实绩录入表单（含 `replace` 覆盖开关）、已录实绩表与删除按钮、预测 vs 实绩与四维偏差归因表 + `WaterfallChart` 归因瀑布图、经验贝叶斯校准建议卡（显式确认复选框，默认不自动生效）、一键「实绩转『我的真实参考店』」（写入 `workspace` 并提示跳转测算页校准）。
    - 底部跨版本对比区（勾选 2–3 个版本，复用 `ComparisonPanel`）。
- **验证**：`cd frontend && npm run typecheck && npm run test -- src/__tests__/views/history.test.tsx` 全绿。

#### `F10`（`cutover-retire-streamlit`，Wave W3，依赖 `W2` 全部任务）
- **独占修改范围**：
  - `app.py`（改写为 Uvicorn 启动 `ria.api.app:app`，默认 `127.0.0.1:8000`，支持 `RIA_HOST`/`RIA_PORT`，未构建 `frontend/dist/` 时给出清晰中文提示）
  - `ria/ui/__init__.py`（仅导出 `flows` 与 `display`）
  - 删除旧 Streamlit 模块：`ria/ui/{main,sections,widgets,views_dialogue,views_location,views_calc,views_report,views_history,charts}.py`
  - `pyproject.toml`、`requirements.txt`、`requirements-dev.txt`、`uv.lock`（彻底移除 `streamlit`、`pandas`、`plotly`，固定 `fastapi`、`uvicorn`、`pydantic`、`httpx` 版本并三处同步）
  - `.gitignore`（补充 `frontend/node_modules/`、`frontend/dist/`、`frontend/playwright-report/`、`frontend/test-results/`）
  - `tests/ui/test_ui_helpers.py`（移除已删 `charts` 断言，保留全部 `display` + `flows` 纯函数单测）
  - 删除旧 AppTest 文件：`tests/ui/{helpers,test_app_views,test_app_dialogue,test_app_errors,test_app_flow,test_app_p0,test_app_p1,test_app_p2}.py`
  - `docs/notes/F10.md`
- **验收要点**：
  - `uv lock && uv sync --frozen` 成功；`python -c "import streamlit"` 失败（已彻底卸载）；`ria/ui/flows.py` 与 `ria/ui/display.py` 正常导入。
  - `uv run python -m pytest tests/unit tests/integration tests/api tests/ui/test_ui_helpers.py -q` 全绿。
  - `uv run python main.py` 旧基线数值 0 漂移；`uv run python scripts/demo.py --no-report` 退出码 0。

#### `F11`（`qa-e2e-visual-docs`，Wave W4，依赖 `F10`）
- **独占修改范围**：
  - `frontend/playwright.config.ts`、`frontend/e2e/**`
  - `tests/e2e/conftest.py`、`tests/e2e/helpers.py`、`tests/e2e/test_full_flow_e2e.py`
  - `tests/acceptance/test_acceptance_ui.py`、`tests/acceptance/test_acceptance_docs.py`、`tests/acceptance/test_acceptance_p1_decision.py`（仅更新 `test_p1_ac8`）、`tests/acceptance/test_acceptance_p2_decision.py`（仅更新 `test_p2_ac8`）
  - `scripts/smoke.sh`（Step 5 升级为：启动真实 FastAPI + 静态前端 → 健康检查 + Playwright 无头冒烟 + 清理进程）
  - `README.md`、`docs/ARCHITECTURE.md`、`docs/TESTING.md`、`docs/DEMO.md`、`docs/ACCEPTANCE.md`、`docs/notes/F11.md`
- **核心交付**：
  - Playwright E2E 完整替代原 Streamlit AppTest 覆盖矩阵：
    1. **全流程 E2E**：对话输入 → 确认待确认项 → 2 候选点查询（mock 徽标）→ 套用社区店模板 + 改月租自动重算 → 保存 v1（confirmed）→ 商场店模板保存 v2（draft）→ 对比 → 回退 v1→v3 → 未确认 v3 应用被中文拒绝 → 确认 → 应用 → 生成报告并**验证真实下载文件名与 Markdown 内容**。
    2. **P0 / P1 / P2 决策链路 E2E**：位置特征诊断 + peer 校准 + 招商核验；实地踩点保存与硬伤拦截 + 双渠道/淡旺季/蒙特卡洛；多点位批量筛选（帕累托/雷达）+ 租约生命周期 NPV/IRR + 投后实绩录入/四维瀑布图/实绩转参考店。
    3. **错误路径 E2E**：非法参数/月份中文报错、MCP 不可用切回 mock、未确认应用拦截。
    4. **SKILL.md §9 视觉/动效/性能/无障碍门禁**：桌面 `1440×900` + 移动 `390×844` 全 5 视图截图存证、`prefers-reduced-motion: reduce` 零半透明残留、0 横向溢出、0 console error、0 外网请求（离线验证）、首屏 JS gzip < 200KB、全键盘 Tab/Enter/Escape 可操作。
  - 更新 `README.md` 及相关文档中的启动命令、目录树、依赖表、测试分层与验收记录。

---

## 6. 依赖迁移与 Streamlit 退役清单

| 维度 | 迁移前（Streamlit） | 迁移后（FastAPI + React/Vite） | 责任任务 |
|---|---|---|---|
| Python 运行依赖 | `streamlit`, `pandas`, `plotly`, `requests`, `python-dotenv`, `PyYAML` | `fastapi`, `uvicorn[standard]`, `pydantic`, `requests`, `python-dotenv`, `PyYAML` | `F0`（增量）→ `F10`（移除旧项并 `uv lock`） |
| Python 开发依赖 | `pytest`, `pytest-cov` | `pytest`, `pytest-cov`, `httpx` | `F0` → `F10` |
| 前端开发依赖（仅构建与测试期） | 无 | `react`, `react-dom`, `vite`, `typescript`, `vitest`, `@testing-library/react`, `@playwright/test`（运行期不依赖 Node） | `F0`（基础）→ `F11`（Playwright） |
| 应用启动命令 | `uv run python -m streamlit run app.py` | 生产/离线：`cd frontend && npm ci && npm run build && cd .. && uv run python app.py`；开发：终端 1 `uv run uvicorn ria.api.app:app --reload` + 终端 2 `cd frontend && npm run dev` | `F10` / `F11` |
| `ria/ui/` 留存 | 11 个模块（8 个 import streamlit/plotly） | 仅保留 `ria/ui/__init__.py`、`ria/ui/flows.py`、`ria/ui/display.py`（纯 Python，供 API、单测与 `scripts/eval_strategy_benchmark.py` 复用） | `F10` |

---

## 7. 验收门禁总表（G0–G4）

| 门禁 | 触发时机 | 必过检查项 |
|---|---|---|
| **G0（基线）** | `F0` 完成 | `uv sync --frozen` 绿；`frontend` `npm ci && npm run typecheck && npm run build` 绿；`GET /api/v1/health` 200；既有全量 `pytest -q` 绿；`ria/contracts.py` 0 改动 |
| **G1（API + 基础套件）** | `W1` 完成 | `pytest tests/api -q` 全绿；`frontend` Vitest（ui + charts）全绿；`tsc --noEmit` 0 错误；W1 4 任务无文件越界 |
| **G2（5 视图完成）** | `W2` 完成 | 5 视图全部接入真实 API，`npm run typecheck && npm run test && npm run build` 全绿；离线 mock 下 5 视图端到端可交互 |
| **G3（退役切换）** | `F10` 完成 | 仓内代码与依赖无 `streamlit`/`pandas`/`plotly` 生产残留；`pytest tests/unit tests/integration tests/api tests/ui/test_ui_helpers.py -q` 全绿；`python3 main.py` 基线 0 漂移；`scripts/demo.py --no-report` 退出码 0 |
| **G4（终局交付）** | `F11` 完成 | ① `bash scripts/smoke.sh` **全步骤 PASS**；② 全量 `pytest -q` 全绿；③ Playwright E2E（全流程 + P0/P1/P2 + 错误路径）全绿；④ SKILL.md §9 验收门 A–F 全绿（1440×900 & 390×844 截图、reduced-motion、0 溢出、0 console error、0 外网请求、首屏 JS < 200KB gz）；⑤ 密钥扫描 0 命中；⑥ `ria/contracts.py` 0 改动 |

---

## 8. 交接与汇报规范

每个子 Agent 完成后必须在 `docs/notes/F#.md` 写明：
1. 完成项与对应计划章节；
2. 改动文件清单（核对未越界）；
3. 实际执行的验证命令与输出摘要；
4. 遗留问题 / 风险 / 若需调整冻结契约的「接口变更申请」（禁止擅自改契约或跨任务改文件）。
