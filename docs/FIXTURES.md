# 夹具与数据来源说明（FIXTURES）

> 适用：`ria/location/fixtures/*.json`（T2 位置示例夹具）、`tests/fixtures/samples.py`（T0 公共样例）、
> `scripts/record_fixtures.py` 与 `ria/location/mcp_probe.py`（受控真实取数）。
> 相关：`docs/SECURITY.md`（凭证）、`docs/TESTING.md`（测试）、`docs/notes/T2.md`（探测记录）、`docs/notes/T0.md`（T0 样例）。

## 1. 两套样例的区别（不要混用）

| | `ria/location/fixtures/*.json`（T2） | `tests/fixtures/samples.py`（T0） |
|---|---|---|
| 定位 | **位置层 mock Provider 的默认数据源**，用于 UI / 演示 / 集成 / 位置层单测 | T0 冻结的**小尺度合成样例**，用于 T3/T5/T6/T7 单元测试与契约自检 |
| 数据来源 | 按《云睿 MCP 核心能力介绍》HTML 内嵌 `verified-data` + 2026-12-29 只读探测真实返回节选重建；其余字段为示例推算并在 `warnings` 明示 | 手写，数值自洽但非真实形态（便于断言） |
| 指数量级 | 商场日均指数 ~1.3×10^6、社区 ~1.2×10^5（与真实 MCP 10^4~10^6 同量级） | 小尺度（~10^2–10^3；参考店指数 1160.67） |
| 站点 | `mock-mall-chunxi`（商场，1 km 圆）、`mock-community-jianshe`（社区，500 m 圆） | `sample_site_spec_mall()` / `sample_site_spec_community()`（同 id 但数值不同） |
| 消费水平 | 四档 `high/mid_high/mid/mid_low/low`（T2 归一化） | 三档 `high/mid/low` |
| `is_mock` | 恒为 `True`，来源 `SourceRef.mcp(is_mock=True)` | `True`，来源 `_mock_source()` |
| 主要使用者 | `MockLocationProvider`、`scripts/demo.py`、T7 UI 默认路径、T3 `test_revenue_t2_fixtures.py` | `tests/conftest.py` fixtures、T1/T3/T5/T6 单测 |

⚠️ **混用陷阱（已知）**：若把 T0 的 `sample_user_profile()`（含参考店指数 1160.67）套到 T2 快照（指数 ~10^6）上，
参考店校准会把日客流放大约 1000 倍。T0 `docs/notes/T0.md` 第 8 节已明确：集成/演示请用
`ria.location.get_provider("mock")` + T4 对话产出的 `profile`（默认不带参考店），或使用与快照**同尺度**的参考店
（见 `docs/DEMO.md` 的参考店校准示例）。

## 2. 位置示例夹具的结构（`ria/location/fixtures/*.json`）

顶层键（`ria/location/fixtures/__init__.py::load_all_fixtures` 自动发现同目录 `*.json`）：

| 键 | 说明 |
|---|---|
| `fixture_id` | 夹具标识（`mall` / `community`） |
| `label` | 中文标签（含「示例夹具（mock）」） |
| `is_mock` | 恒为 `true` |
| `fixture_month` | 统计月份（`202609`） |
| `retrieved_at` | 夹具整理时间（ISO 时间戳） |
| `provenance` | `{summary, sections}`：逐段说明每个字段来自「HTML verified-data / 只读探测真实返回节选 / 示例推算」 |
| `site` | `SiteSpec` 字段（`id/name/type/address/longitude/latitude/adcode/radius_m/wkt/month/city/business_district/is_mock`） |
| `capabilities` | 该夹具覆盖的能力配置（几何、stats_type、日型、分类码、可达分钟数） |
| `demographics` | 常驻客群：`uv_index`、年龄/性别/消费水平/餐饮消费水平/餐饮偏好分布、`tgi`、`raw_metrics` |
| `visitor_profile` | 访客客群（同 `DEMOGRAPHIC_KEYS` 结构） |
| `daily_traffic` | `{workday, weekend, holiday}` 月均天级**相对指数** |
| `hourly_traffic` | `{"17": 指数, "18": ..., "19": ...}` 月均小时级**相对指数**（仅 HTML 节选的 3 个小时，不臆造缺失小时） |
| `competition` | `category_code / category_name / radius_m / count / density_per_km2 / items / items_truncated / queried_count` |
| `reach` | `walk / bike / drive` 覆盖面积（km²）与 `summary` |
| `warnings` | 固定含「示例数据（mock）」「指数不是人数、非实时」，以及各字段的示例推算声明 |

两套夹具要点：

| 项 | `mall.json`（示例·春熙路商圈商场店） | `community.json`（示例·建设路社区店） |
|---|---|---|
| 围栏 | 1 km 圆形围栏（`CIRCLE(104.0817 30.6570, 1000)`） | 500 m 圆形围栏（`CIRCLE(104.1020 30.6690, 500)`） |
| 常驻 `uv_index` | 95,757（**2026-12-29 只读探测真实返回节选**） | 6,343（HTML verified #6） |
| 访客 `uv_index` | 1,435,011（HTML verified #7） | 130,159（HTML verified #4） |
| 日型指数 | 周末 1,435,011（HTML）；工作日/节假日为示例推算（×0.62 / ×1.10） | 同左（周末 130,159） |
| 小时客流 | 17/18/19 点（HTML #8） | 17/18/19 点（HTML #6） |
| 竞争 | 155 条（2026-12-29 探测实测，分类码 `050300`，密度 49.34 个/km²） | 14 条（示例对照值，密度 17.83 个/km²） |
| 可达圈 | 步行 10 分钟 0.8185 km² / 驾车 3.81 / 骑行 6.74（HTML #16/#17） | 步行 10 分钟 0.62 / 15 分钟 1.35（示例推算） |
| 消费水平/餐饮消费 | 四档 `high/mid_high/mid/mid_low/low`（探测真实返回 + 归一化） | 示例对照值（`dining_consumption_level` 为价格段桶键） |

口径：**所有指数均为相对指数，不是人数；月级/月均数据非实时**；`consumption_level` 为四档（`mid_high` 一并保留）；
`tgi` 键为 `profile:item`、值为比值（1.0=城市基准，不是百分比）；`reach` 不按月统计（可达圈来源 `month=None`）。

## 3. `verified-data` 与探测出处

- **HTML verified-data / 官方示例**：`餐饮开店选址与投资测算 Agent-云睿MCP核心能力介绍.html` 中标注的官方示例返回
  （客群 uv/年龄/性别、小时客流 17/18/19 点、可达圈示例、TGI 等），夹具 `provenance.sections` 逐段注明「HTML verified #N」。
- **2026-12-29 只读探测（5 次，均有记录）**：`initialize`、`tools/list`（24 个工具落盘 `ria/location/tool_registry.json`）、
  `amap_v3_place_text`（春熙路候选点）、`amap_gapi_poi_query_category_brand_cnt`（050300 → 155 条，0.5 积分）、
  `amap_gapi_month_wkt_pmnt_insight`（1 km 常驻 `uv=95757` + 消费水平等，2.5 积分）；累计观测计费 3.0 积分。
  完整记录见 `docs/notes/T2.md` 第 2 节。
- **示例推算 / 示例对照**：夹具中未从上述来源取得的字段（如社区店竞争数量、工作日/节假日指数、消费水平对照值、可达圈面积）
  标为「示例推算/示例对照」，并在 `warnings` 逐条写明——**不是真实数据**。
- **不得把 mock 当真实**：`MockLocationProvider` 构造的 `SiteSpec` 恒为 `is_mock=True`，来源 `SourceRef.mcp(tool="mock.fixtures", is_mock=True)`；
  每次 `fetch_snapshot` 的 `sources` 全部带 `is_mock=True`；报告与 UI 必须显示「示例数据（mock）」。
- **`tests/fixtures/samples.py`（T0）**：`sample_site_spec_mall/community`、`sample_snapshot_mall/community`、
  `sample_revenue_estimate`、`sample_cost_params(_community)`、`sample_calc_result(_community)`、`sample_user_profile`、
  `sample_plan_version`、`sample_comparison_result`、`sample_report_data`；对应 pytest fixtures 见 `tests/conftest.py`；
  JSON 形态示例在 `tests/fixtures/sample_dumps/*.json`（只读，不手改）。

## 4. 受控真实取数（默认不联网）

真实取数只在**显式开关 + 手工脚本**下发生，不进入 pytest 默认路径、不影响离线演示；每次调用都消耗 MCP 积分（赛题额度 3000）。

### 4.1 `ria.location.mcp_probe`（只读探测，上限 5 次/运行）

```bash
# 只看本地 tool_registry.json 摘要（不联网，无需开关）
.venv/bin/python -m ria.location.mcp_probe --show-registry

# 未设置 RIA_REAL_MCP=1：直接退出并给中文提示（不发起任何请求）
.venv/bin/python -m ria.location.mcp_probe

# 显式开启：initialize + tools/list（不计积分；单次运行最多 MAX_REQUESTS=5 次 HTTP 往返）
RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe
# 重新落盘工具注册表
RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe --write-registry
# 只读冒烟单个工具（会消耗积分，谨慎）
RIA_REAL_MCP=1 .venv/bin/python -m ria.location.mcp_probe \
  --smoke amap_gapi_poi_query_category_brand_cnt \
  --arguments '{"type":"circle","typeInfo":"104.0817,30.6570,1","brandOrCategory":"category","code":"050300","ds":"202609"}'
```

- 端点与鉴权读取本地 `.env` 的 `AMAP_MCP_URL` / `AMAP_MCP_TOKEN`（`ria/location/mcp_client.py::_resolve_credential`）；
  脚本**不打印 token、不打印带凭证 URL、不打印请求头**。
- `MAX_REQUESTS = 5`（含 `initialize` / `tools/list`），超出即中止；只做只读操作。

### 4.2 `scripts/record_fixtures.py`（取一份真实快照写夹具，默认不联网）

```bash
# 1) 列出内置示例候选点（不联网）
.venv/bin/python scripts/record_fixtures.py --list

# 2) 先 dry-run 看调用计划（不联网，打印「凭证已配置/未配置」，不打印值）
.venv/bin/python scripts/record_fixtures.py --site mock-mall-chunxi --month 202609 --dry-run

# 3) 真实取数（需显式 RIA_REAL_MCP=1；经缓存与额度保护）
RIA_REAL_MCP=1 .venv/bin/python scripts/record_fixtures.py \
  --site mock-mall-chunxi --month 202609 \
  --out ria/location/fixtures/recorded_mall_202609.json

# 4) 用真实地名解析候选点（调用 amap_v3_place_text）
RIA_REAL_MCP=1 .venv/bin/python scripts/record_fixtures.py \
  --query "成都春熙路" --city 成都 --month 202609 --dry-run
```

- 安全门禁：脚本内部 `LOCATION_PROVIDER=mcp` + **显式 `RIA_REAL_MCP=1`** 才会联网；否则拒绝并退出（中文提示）。
- 额度：单次运行最多 `DEFAULT_MAX_CALLS = 12` 次工具调用（`--max-calls` 可调小）；`LocationStore` 另有
  `RIA_LOCATION_MAX_CALLS`（默认 60）/ `RIA_LOCATION_MAX_CREDITS`（默认 3000）/ `RIA_LOCATION_CREDIT_ESTIMATE`（默认 2.5 积分）
  保护，超限抛中文 `RiaUnavailableError`；缓存命中不消耗积分。
- 输出文件：`fixture_id / label / is_mock=false / fixture_month / provenance.note="真实 MCP 取数" / snapshot.to_dict()`；
  **不含任何 token / URL**。默认 `out` 名 `recorded_<site>_<month>.json`，已被 `.gitignore` 忽略（真实取数结果不入库）。
- 目录中 `recorded_*.json` 被 `MockLocationProvider` 自动发现为候选点；若要让真实夹具进入离线演示，请人工审阅并改名/脱敏后再提交（见第 5 节）。

### 4.3 缓存与月份

- 缓存文件默认 `data/location_cache.json`（`RIA_LOCATION_CACHE_PATH` 可改；`RIA_LOCATION_CACHE=0` 关闭），
  TTL 默认 720 小时（`RIA_LOCATION_CACHE_TTL_HOURS`）；键 = `sha256(provider, tool, 规范化参数, month)`。
- 测试隔离：`tests/conftest.py` 默认把 `RIA_LOCATION_CACHE_PATH` 指向临时目录（`tests/{ui,integration,e2e,acceptance}/conftest.py`
  另把 DB/缓存指向 `tmp_path` 并固定 `RIA_REAL_MCP=0`），因此跑 `pytest` 不会在 `data/` 落缓存；
  `scripts/smoke.sh` 同样把 DB/缓存放到 `mktemp` 临时目录并在退出时清理。
- 统计月份 `RIA_DATA_MONTH`（默认 `202609`）；mock 夹具 `fixture_month=202609`，月份不一致时 `warnings` 会提示。

### 4.4 `RIA_REAL_MCP` 语义（与脚本/Provider 一致）

| 值（进程环境变量） | `McpLocationProvider`（`LOCATION_PROVIDER=mcp`） | `mcp_probe` / `record_fixtures` |
|---|---|---|
| 未设置 / 空 | 非测试环境按 `.env` 凭证正常调用；pytest 环境默认拒绝真实联网（中文报错，除非注入离线 transport） | 拒绝联网并退出（中文提示） |
| `0` / `false` / `no` / `off` | **硬关闭**（中文 `RiaUnavailableError`，提示切回 `LOCATION_PROVIDER=mock`）；`scripts/smoke.sh` 默认导出 `=0` | 拒绝联网 |
| `1` / `true` / `yes` / `on` | 允许真实调用（含 pytest 内显式真实冒烟） | 允许联网（仍受 `MAX_REQUESTS=5` / `DEFAULT_MAX_CALLS=12` 与缓存/额度保护） |

> `RIA_REAL_MCP` 只读进程环境变量（不从 `.env` 自动加载）；`.env` 只用于 `AMAP_MCP_URL/AMAP_MCP_TOKEN` 等凭证兜底。

## 5. 如何新增夹具

1. **mock 夹具（入库）**：在 `ria/location/fixtures/` 新增 `<name>.json`，字段结构照第 2 节（顶层键 + `site` + `demographics` +
   `visitor_profile` + `daily_traffic` + `hourly_traffic` + `competition` + `reach` + `warnings` + `provenance`）。
   `MockLocationProvider` 会自动发现并作为候选点提供（`ria/location/fixtures/__init__.py::list_fixtures`）。
2. **必须标注**：`is_mock: true`；`warnings` 固定含「示例数据（mock）」「指数不是人数、非实时」；
   `provenance.sections` 写清每段数据来自「HTML verified / 探测真实返回 / 示例推算」，示例推算值不得写成实测；
   来源条目 `SourceRef.mcp(..., is_mock=True)`。
3. **不臆造缺失数据**：缺失的小时/画像字段宁缺勿造；如为示例假设，在 `warnings` 与 `provenance` 明示。
4. **测试**：`tests/unit/test_location_provider.py`、`tests/unit/test_location_registry.py` 会校验夹具结构、mock 标识与密钥扫描；
   新增夹具请补一条结构/来源断言（T2 归属文件）。T0 公共样例（`tests/fixtures/samples.py`）归 Lead，不随意修改。
5. **真实取数夹具**：用 `scripts/record_fixtures.py` 输出后人工审阅；**不要**把真实取数文件直接提交为示例（文件名 `recorded_*` 已被忽略）；
   如需入库，请确认无凭证、无敏感字段，并改名为 `<name>.json` 且同步 `provenance`（标注真实取数月份与工具）。
6. **分类/品牌代码**：新增分类码写入 `config/location_codes.yaml`，逐条标 `source` 与 `verified`（未实测标 `false`）；
   品牌代码暂无可靠来源，不收录。

## 6. 安全底线（与 `docs/SECURITY.md` 一致）

- **禁止把 `AMAP_MCP_TOKEN` / `AMAP_MCP_URL` / `AMAP_API_KEY` / `LLM_API_KEY` 写入夹具、`tool_registry.json`、日志、报告或文档**；
  夹具只保留「工具名 + 参数 + 统计月份 + 是否 mock + 取数时间」。
- `ria/location/mcp_client.py::_redact` 会把错误信息中的 token 替换为 `***`；`tool_registry.json` 只含 `Authorization: Bearer <AMAP_MCP_TOKEN>` 占位说明。
- `tests/unit/test_location_registry.py` 含密钥扫描用例（对仓库文件检查常见凭证形态）；T9 另有验收级密钥扫描
  （`tests/acceptance/test_acceptance_security.py`）与 `scripts/smoke.sh` 第 6 步（见 `docs/TESTING.md`、`docs/SECURITY.md`）。
- 真实取数失败（缺凭证 / 鉴权失败 / 网络不可用 / 额度用尽 / `RIA_REAL_MCP=0` 硬关闭）都会转成中文 `RiaUnavailableError`
  并提示切回 `LOCATION_PROVIDER=mock`；离线演示不依赖任何真实取数。
