# 凭证与安全说明（SECURITY）

> 覆盖清单 **30（凭证与密钥安全）**；与 `docs/notes/T2.md`（MCP 客户端脱敏 / 探测限额）、`docs/FIXTURES.md`（夹具不含凭证）、
> `.env.example`（变量清单）、`.gitignore`（忽略规则）保持一致。
> 核心原则：**真实凭证只存在于本地 `.env`（已被忽略，不入库）；仓库内任何文件（代码/文档/夹具/日志/报告/测试）都不得出现真实凭证。**

## 1. `.env` 不入库（已验证）

`.gitignore` 关键规则（仓库根目录）：

```gitignore
.env                 # 真实凭证文件，永不入库
.env.*               # .env.local / .env.production 等一律忽略
!.env.example        # 只有样例文件入库（不含真实值）
data/                # 运行数据（SQLite / 缓存 / 演示输出）
ria/location/fixtures/recorded_*.json   # 真实取数夹具（非示例数据）
.venv/  __pycache__/  .pytest_cache/  .coverage*  htmlcov/  *.log  tmp/  .cache/
```

验证命令（应输出 `.gitignore` 命中行；`git ls-files .env` 应为空）：

```bash
git check-ignore -v .env
git ls-files | grep -x ".env" || echo "OK: .env 未入库"
git log --all --oneline -- .env    # 应无输出（历史上也从未提交）
```

`.env.example` 与真实 `.env` 分开维护：`.env.example` 只列变量名、默认值与说明，**所有值留空或为公开默认值**；
不要把本地 `.env` 中的地址/token 复制到 `.env.example`、`docs/`、`tests/` 或 `config/`。

## 2. 变量清单（`.env.example` 已列全，共 18 个；以代码实际读取为准）

| 变量 | 默认 | 是否敏感 | 说明 |
|---|---|---|---|
| `AMAP_MCP_URL` | 空 | **是**（可暴露内部端点） | 云睿 MCP 端点（本地 `.env` 配置；`mcp_client` 在环境变量缺失时读 `.env`） |
| `AMAP_MCP_TOKEN` | 空 | **是** | 云睿 MCP Bearer 令牌（请求头 `Authorization: Bearer <token>`） |
| `AMAP_API_KEY` | 空 | **是** | 高德 REST API Key（地址解析/周边 POI 兜底，可选） |
| `LLM_API_KEY` | 空 | **是** | OpenAI-compatible LLM API Key（可选，仅对话抽取增强） |
| `LLM_BASE_URL` | 空 | 否（但可含私有地址） | LLM 接口基址（可选） |
| `LLM_MODEL` | 空 | 否 | LLM 模型名（可选） |
| `LOCATION_PROVIDER` | `mock` | 否 | `mock` / `mcp` |
| `RIA_LLM_PROVIDER` | `none` | 否 | `none` / `openai_compatible` |
| `RIA_DB_PATH` | `data/ria.db` | 否 | 方案库 SQLite 路径 |
| `RIA_DATA_MONTH` | `202609` | 否 | 位置数据统计月份 `YYYYMM` |
| `RIA_LOCATION_CACHE` | `1` | 否 | `0` 关闭位置缓存包装 |
| `RIA_LOCATION_CACHE_PATH` | `data/location_cache.json` | 否 | 缓存 JSON 路径（测试经 `tests/conftest.py` 指向临时目录） |
| `RIA_LOCATION_CACHE_TTL_HOURS` | `720` | 否 | 缓存有效期（小时） |
| `RIA_LOCATION_MAX_CALLS` | `60` | 否 | 单次运行最大真实调用次数 |
| `RIA_LOCATION_MAX_CREDITS` | `3000` | 否 | 最大积分额度（赛题额度 3000） |
| `RIA_LOCATION_CREDIT_ESTIMATE` | `2.5` | 否 | 返回无 `chargeCnt` 时的单次积分估算 |
| `RIA_LOCATION_REACH_MODES` | `walk` | 否 | 可达圈模式（扩展会增加真实调用） |
| `RIA_REAL_MCP` | 空（未设置） | 否 | 真实 MCP 联网开关（**仅进程环境变量生效，不从 `.env` 自动加载**）：`0/false/no/off` → 硬关闭真实调用（`McpLocationProvider` 抛中文 `RiaUnavailableError` 提示切回 mock；`scripts/smoke.sh` 默认导出 `=0`；pytest 默认禁止真实联网）；`1` → 允许真实调用，也是 `mcp_probe` / `record_fixtures` 的联网门禁（未设 `=1` 两脚本拒绝联网）；未设置时真实模式按凭证正常调用 |

凭证解析顺序（`ria/location/mcp_client.py::_resolve_credential`）：显式参数 > 环境变量 > 本地 `.env`；
`amap_service.py::_load_dotenv_if_available` 仅用 `load_dotenv(override=False)` 补缺，不覆盖已设置的环境变量。
`RIA_REAL_MCP` 只由 `ria/location` 的代码直接读进程环境变量（`os.getenv`），不经过 `.env` 兜底。

## 3. 日志 / 报告 / 异常不打印 token（已实现并有单测）

| 风险点 | 处理 | 位置 |
|---|---|---|
| MCP 请求头 / URL 可能进异常信息 | 所有异常消息把 token 替换为 `***`，中文错误只描述状态码/原因 | `ria/location/mcp_client.py::_redact`；`tests/unit/test_location_mcp_client.py` 断言异常不含 token / URL |
| 报告里出现带查询串的来源 URL | 报告附录只展示去掉查询串的 URL | `ria/report/builder.py::_safe_url` |
| `SourceRef.params / note` 写入凭证 | 契约约定禁止（`docs/notes/T0.md` §3.1）；各模块只写工具名、参数与统计月份 | `ria/location/*`、`ria/revenue/*` |
| LLM 适配器异常可能带 Key / URL | 异常统一转中文并剥离配置值；提示词不含凭证 | `ria/agent/llm.py`；`tests/unit/test_agent_llm.py` |
| `scripts/record_fixtures.py --dry-run` | 只打印「凭证已配置 / 未配置」，不打印值 | `scripts/record_fixtures.py::_credentials_configured` |
| `tool_registry.json` / 夹具 / 文档 | 只出现占位符（如 `Authorization: Bearer <AMAP_MCP_TOKEN>`），无真实值 | `ria/location/tool_registry.json`、`ria/location/fixtures/*.json` |
| 演示脚本输出 | 不读取、不打印任何凭证；强制 `LOCATION_PROVIDER=mock`、`RIA_LLM_PROVIDER=none` | `scripts/demo.py` |

通用约束：
- 不要 `print(os.environ)` / 不要 `logging` 请求头；排查问题时只打印「是否已配置」（布尔）与状态码；
- 新增测试不得依赖真实凭证，也不得把凭证写入断言期望值；
- 报告/演示 Markdown 输出在 `data/`（`.gitignore` 已忽略），不要写进 `docs/` 并提交。

## 4. 密钥扫描方法（可重复执行）

```bash
cd /home/behd/projects/Restaurant_Investment_AI/Restaurant_Investment_AI

# 1) .env 被忽略且未入库
git check-ignore -v .env
git ls-files | grep -x ".env" || echo "OK: .env 未入库"

# 2) 仓库文本中是否出现变量赋值的「真实值」（排除 .env.example 与 .env）
git grep -nE "(AMAP_MCP_TOKEN|AMAP_API_KEY|LLM_API_KEY|AMAP_MCP_URL)[[:space:]]*=[[:space:]]*[^[:space:]#]" \
  -- . ':(exclude).env.example' || echo "OK: 未发现赋值型凭证"

# 3) 用本地 .env 中的真实值做全仓比对（只在内存比对，不打印任何值）
.venv/bin/python - <<'PY'
import os, pathlib
vals = []
for line in pathlib.Path(".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v and any(t in k.upper() for t in ("TOKEN", "KEY", "URL")):
            vals.append(v)
skip = {".git", ".venv", "__pycache__", ".pytest_cache", "data", ".pi"}
hits = 0
for p in pathlib.Path(".").rglob("*"):
    if not p.is_file() or any(part in skip for part in p.parts):
        continue
    if p.name == ".env":
        continue
    try:
        text = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        continue
    for v in vals:
        if v in text:
            hits += 1
            print("HIT:", p)
print("凭证值命中数：", hits)
PY

# 4) 单元/验收测试内置的密钥扫描用例
.venv/bin/python -m pytest tests/unit/test_location_registry.py tests/unit/test_location_mcp_client.py -q
.venv/bin/python -m pytest tests/acceptance/test_acceptance_security.py -q

# 5) 一键冒烟（含第 6 步「密钥与 .env 安全检查」；也可单独运行）
bash scripts/smoke.sh
```

判定标准：第 1 步命中 `.gitignore` 且 `git ls-files` 无 `.env`；第 2、3 步零命中（`tests/` 中不出现真实值）；
第 4、5 步全绿。扫描结果记录在 `docs/notes/T8.md` 与 `docs/ACCEPTANCE.md` §6（T9 验收 + `scripts/smoke.sh` 步骤 6 均自动执行）。

## 5. 若 token 曾泄露：轮换流程

> 触发情形：`.env` 被误提交/误发、日志或截图出现 token、MCP 端点与令牌外泄、怀疑被他人使用。

1. **立即吊销旧凭证**
   - 云睿 MCP：登录云睿/高德控制台（或联系赛题对接人）**吊销/删除**已泄露的令牌，重新生成新的 `AMAP_MCP_TOKEN`（如端点也泄露，一并更换 `AMAP_MCP_URL`）；
   - 高德 REST：控制台删除旧 Key 并新建 `AMAP_API_KEY`（可配置 IP/Referer 白名单）；
   - LLM：在服务商控制台吊销旧 `LLM_API_KEY` 并新建。
2. **更新本地 `.env` 并验证**
   - 只改本地 `.env`（不入库）；确认 `.env` 仍被忽略（`git check-ignore -v .env`）；
   - 重启正在运行的应用/终端会话；用 `RIA_REAL_MCP=1 ... mcp_probe`（只 `initialize + tools/list`，不计积分）验证新凭证可用。
3. **排查历史与产物**
   - `git log --all -p -- .env`、`git log --all -S "<旧 token 的前缀>"`（只查是否出现，不把完整 token 贴进 issue/聊天）；
   - 若已被提交：即使撤销提交，历史对象仍在 → **以轮换后的新凭证为最终修复**，再由仓库负责人评估是否重写历史/限制仓库可见性；
   - 检查是否写入日志/报告/夹具/截图：`grep` 扫描 `data/`、`docs/`、`tests/`、`ria/location/fixtures/`、`*.log`、缓存 JSON。
4. **评估额度消耗**
   - 缓存与额度统计：`ria.location.cache_quota_status()` / `data/location_cache.json` 的 `quota`（`used_calls / used_credits / by_tool`）；
   - 在云睿/高德控制台核对调用量与积分消耗（赛题总积分 3000）；发现异常消耗立即向 Lead/赛题方报告并更换凭证。
5. **复盘与加固**
   - 确认 `.gitignore` 覆盖 `.env*`、`data/`、缓存/日志；新增文件走密钥扫描（第 4 节）；
   - 不在群聊/报告/提交信息中出现任何凭证片段；必要时通知项目 Lead 与所有协作者在本机同步更换。
6. **记录**
   - 在 `docs/notes/T#.md`（或事故记录）写明：发现时间、泄露范围、吊销/重建时间、额度核对结果、扫描结果；**不写凭证值**。
   - 参考事件：`docs/notes/T7.md` §7 记录了一次手工 AppTest 探索误触发的真实 MCP 抓取（未打印/记录 token，临时缓存已删除，未写入仓库）；
     该事件属「使用审计」范畴而非凭证泄露，但提示应在手工探索时显式设置 `RIA_REAL_MCP=0` 或使用 mock 模式，并在云睿控制台核对积分。

## 6. 数据最小化与 mock 声明

- **不采集个人信息**：位置数据只使用月级/月均聚合指数与分布（uv 指数、年龄/性别/消费分布、竞争数量、可达面积），
  不采集任何个人身份信息、不接真实客户/经营系统、不访问真实门店数据。
- **最小请求**：默认 `LOCATION_PROVIDER=mock` 不联网；真实 MCP 只用于 9 项 MVP 核心能力，
  由 `RIA_LOCATION_MAX_CALLS` / `RIA_LOCATION_MAX_CREDITS` / 缓存 TTL / `RIA_REAL_MCP` 门禁共同约束
  （`=0` 硬关闭；`mcp_probe` / `record_fixtures` 需 `=1`；pytest 环境默认拒绝联网）；
  探测脚本单次 ≤5 次请求、取数脚本 ≤12 次调用。验收与演示脚本 `scripts/smoke.sh` 固定导出 `RIA_REAL_MCP=0`。
- **mock 明确标注**：mock 位置数据的 `SiteSnapshot.is_mock=True`、`SourceRef.is_mock=True`，
  `warnings` 含「示例数据（mock）」「指数不是人数、非实时」；报告副标题/位置章节/附录、UI 顶部都显示 mock 徽标。
- **指数口径**：不把指数说成人数、不把月均说成实时；任何「指数→人数」换算只通过同口径参考店或显式锚点，并给出区间与警告。
- **确认门禁**：AI 推断/默认建议的字段（`ai_inferred_unconfirmed`）必须经用户确认后才进入 `confirmed_payload()`、计算与报告。
- **可追溯**：每个金额/系数挂 `SourceRef`（用户输入 / 公开资料 / MCP / 行业基准 / 模型假设），报告附录给出来源编号。

## 7. 不构成投资建议

- 报告（`ReportData.disclaimer`）、界面与 `scripts/demo.py` 输出固定声明：**不构成投资建议**，不代替用户做投资决策。
- 禁用绝对化/承诺性措辞（`ria/report/advice.py::FORBIDDEN_ABSOLUTE_WORDS`：保证、稳赚、一定赚钱、肯定赚、包赚、必然、绝对），
  上游文案统一经 `soften_absolute_wording` 软化。
- 成本/租金/人工/品类基准等均为示例参考或模型假设，需按当地实际与品牌方合同核实。

## 8. 禁止事项清单（提 PR / 提交前自查）

- [ ] 没有把 `.env`、缓存、SQLite、真实取数夹具（`recorded_*.json`）提交入库；
- [ ] 没有在代码/文档/测试/夹具/日志/报告中写入真实 token、Key 或带凭证 URL；
- [ ] `.env.example` 只含变量名与公开默认值；
- [ ] 新增代码不打印环境变量/请求头；异常信息经过脱敏；
- [ ] 测试全部离线（mock + 规则抽取），不访问真实 MCP/LLM/外网；
- [ ] 真实取数只在明确开关下、有额度保护与次数上限；
- [ ] 用户可见输出包含 mock 徽标（如适用）与「不构成投资建议」免责声明。
