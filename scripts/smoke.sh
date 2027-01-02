#!/usr/bin/env bash
# 餐饮开店选址与投资测算 Agent — 离线一键冒烟（T9 交付）
#
# 用法： bash scripts/smoke.sh
# 行为： 默认离线（LOCATION_PROVIDER=mock / RIA_LLM_PROVIDER=none / RIA_REAL_MCP=0），
#        不访问真实 MCP / LLM / 外网；临时数据库与缓存写入 mktemp 目录并在退出时清理。
# 步骤： 1) 环境检查（FastAPI 栈 / 旧栈已移除） 2) 全量 pytest 3) 旧基线 python3 main.py
#        4) 离线演示 demo.py 5) 前端构建 + FastAPI/SPA 启动 + Playwright 无头冒烟
#        6) 密钥与 .env 安全检查
# 退出码：0 = 全部通过；非 0 = 存在失败步骤（同时输出中文分节与 PASS/FAIL 汇总）。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="$ROOT/.venv/bin/python"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ria-smoke-XXXXXX")"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

# 默认离线开关（已显式设置时尊重外部值；但仍禁止真实 MCP）
export LOCATION_PROVIDER="${LOCATION_PROVIDER:-mock}"
export RIA_LLM_PROVIDER="${RIA_LLM_PROVIDER:-none}"
export RIA_REAL_MCP="${RIA_REAL_MCP:-0}"
export RIA_DATA_MONTH="${RIA_DATA_MONTH:-202609}"
export RIA_DB_PATH="$TMP_DIR/smoke.db"
export RIA_LOCATION_CACHE_PATH="$TMP_DIR/location_cache.json"

PASS_COUNT=0
FAIL_COUNT=0
SUMMARY=()

section() {
  printf '\n========== %s ==========\n' "$1"
}

record_pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  SUMMARY+=("PASS  $1")
  printf '[PASS] %s\n' "$1"
}

record_fail() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  SUMMARY+=("FAIL  $1")
  printf '[FAIL] %s\n' "$1"
}

run_step() {
  local name="$1"
  shift
  section "$name"
  local status=0
  "$@" || status=$?
  if [ "$status" -eq 0 ]; then
    record_pass "$name"
  else
    record_fail "$name（退出码 $status）"
  fi
}

# ---------------------------------------------------------------------------
# 步骤实现
# ---------------------------------------------------------------------------

step_env() {
  if [ ! -x "$PY" ]; then
    echo "缺少可用的项目虚拟环境：$PY（请先按 README 执行 uv sync --frozen；或 uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r requirements-dev.txt）"
    return 1
  fi
  echo "项目 Python：$("$PY" --version 2>&1)"
  echo "系统 Python：$(python3 --version 2>&1)"
  "$PY" -c "import pytest, fastapi, uvicorn, pydantic, httpx, yaml, dotenv, requests" || {
    echo "缺少运行/测试依赖（pytest/fastapi/uvicorn/pydantic/httpx/PyYAML/python-dotenv/requests）"
    return 1
  }
  if "$PY" -c "import streamlit" >/dev/null 2>&1; then
    echo "已退役的旧界面依赖仍可导入（streamlit 应已移除）"
    return 1
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "缺少 npm（构建与 Playwright 冒烟需要 Node/npm；请先安装 Node 20+）"
    return 1
  fi
  if [ ! -d frontend/node_modules ]; then
    echo "缺少 frontend/node_modules：请先执行 cd frontend && npm ci"
    return 1
  fi
  echo "离线默认：LOCATION_PROVIDER=$LOCATION_PROVIDER ｜ RIA_LLM_PROVIDER=$RIA_LLM_PROVIDER ｜ RIA_REAL_MCP=$RIA_REAL_MCP ｜ RIA_DATA_MONTH=$RIA_DATA_MONTH"
  return 0
}

step_pytest() {
  "$PY" -m pytest -q
}

step_main_baseline() {
  local out="$TMP_DIR/main.out"
  python3 main.py > "$out" 2>&1 || {
    echo "python3 main.py 运行失败："
    tail -20 "$out"
    return 1
  }
  local token
  for token in "305000" "81000" "63850" "17150" "17.784256" "101.14" "54615.38" "5000" "29624" "5324"; do
    if ! grep -q -- "$token" "$out"; then
      echo "旧基线输出缺少预期数值：$token"
      return 1
    fi
  done
  echo "旧基线已匹配：初始投入 305000 / 月营收 81000 / 月成本 63850 / 月净利 17150 / 回本 17.784256… / 保本 101.14→102 / 月保本营收 54615.38 / 超支 5000 / 三情景 29624·17150·5324"
  return 0
}

step_demo() {
  local log="$TMP_DIR/demo.log"
  "$PY" scripts/demo.py --db "$TMP_DIR/demo.db" --no-report > "$log" 2>&1 || {
    echo "scripts/demo.py 运行失败："
    tail -40 "$log"
    return 1
  }
  if ! grep -q "示例数据" "$log"; then
    echo "demo 输出缺少 mock 示例数据标识"
    return 1
  fi
  if ! grep -q "不是人数" "$log"; then
    echo "demo 输出缺少「指数不是人数」口径提示"
    return 1
  fi
  if ! grep -q "不构成投资建议" "$log"; then
    echo "demo 输出缺少「不构成投资建议」免责声明"
    return 1
  fi
  echo "离线演示 8 步完成（退出码 0）；输出含：示例数据 / 指数不是人数 / 不构成投资建议"
  return 0
}

step_web_smoke() {
  # 1) 前端生产构建校验（frontend/dist 必须存在且可被 FastAPI 托管）
  if ! (cd frontend && npm run build > "$TMP_DIR/frontend_build.log" 2>&1); then
    echo "前端构建失败，日志末尾："
    tail -30 "$TMP_DIR/frontend_build.log"
    return 1
  fi
  if [ ! -f frontend/dist/index.html ]; then
    echo "缺少 frontend/dist/index.html（前端构建产物不完整）"
    return 1
  fi
  echo "前端构建通过：frontend/dist/index.html 已生成"

  # 2) 短时启动真实 FastAPI + 静态 SPA（离线、临时 DB/缓存）
  local port="${RIA_SMOKE_PORT:-8021}"
  local pid=""
  local log="$TMP_DIR/web_smoke.log"
  RIA_HOST=127.0.0.1 RIA_PORT="$port" \
  RIA_DB_PATH="$TMP_DIR/web_smoke.db" \
  RIA_LOCATION_CACHE_PATH="$TMP_DIR/web_smoke_cache.json" \
  LOCATION_PROVIDER=mock RIA_LLM_PROVIDER=none RIA_REAL_MCP=0 RIA_DATA_MONTH=202609 \
  "$PY" app.py > "$log" 2>&1 &
  pid=$!

  cleanup_web() {
    if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  }
  trap 'cleanup_web' RETURN

  local ready=0
  for _ in $(seq 1 60); do
    if curl -fsS --noproxy '*' "http://127.0.0.1:${port}/api/v1/health" > "$TMP_DIR/health.json" 2>/dev/null; then
      ready=1
      break
    fi
    sleep 0.25
  done
  if [ "$ready" -ne 1 ]; then
    echo "FastAPI 启动超时；服务日志："
    tail -30 "$log"
    cleanup_web
    return 1
  fi

  local health_code root_code
  health_code="$(curl -sS --noproxy '*' -o "$TMP_DIR/health.json" -w '%{http_code}' "http://127.0.0.1:${port}/api/v1/health")"
  root_code="$(curl -sS --noproxy '*' -o "$TMP_DIR/index.html" -w '%{http_code}' "http://127.0.0.1:${port}/")"
  if [ "$health_code" != "200" ] || [ "$root_code" != "200" ]; then
    echo "HTTP 探测失败：/api/v1/health=$health_code /=$root_code"
    tail -20 "$log"
    cleanup_web
    return 1
  fi
  if ! grep -q '"status"' "$TMP_DIR/health.json"; then
    echo "/api/v1/health 返回缺少 status 字段"
    cleanup_web
    return 1
  fi
  if ! grep -q '<div id="root"></div>' "$TMP_DIR/index.html"; then
    echo "/ 未返回 SPA index.html（缺少 #root 挂载点）"
    cleanup_web
    return 1
  fi
  echo "FastAPI/SPA 探测通过：GET /api/v1/health = 200，GET / = 200（#root 挂载点存在）"

  # 3) Playwright 无头核心冒烟（复用上面已启动的 FastAPI+SPA，离线）
  if ! (cd frontend && RIA_E2E_PORT="$port" RIA_E2E_BASE_URL="http://127.0.0.1:${port}" \
      npx playwright test e2e/full-flow.spec.ts --reporter=line > "$TMP_DIR/playwright_smoke.log" 2>&1); then
    echo "Playwright 无头冒烟失败，日志末尾："
    tail -40 "$TMP_DIR/playwright_smoke.log"
    cleanup_web
    return 1
  fi
  echo "Playwright 无头核心冒烟通过：full-flow.spec.ts（对话→点位→测算→版本→报告下载，0 console error）"

  cleanup_web
  trap - RETURN
  return 0
}

step_security() {
  if command -v git >/dev/null 2>&1 && [ -d .git ]; then
    if ! git check-ignore -q .env; then
      echo ".env 未被 .gitignore 忽略"
      return 1
    fi
    if git ls-files | grep -qx ".env"; then
      echo ".env 已被 git 跟踪（不得入库）"
      return 1
    fi
  else
    echo "（未检测到 git 工作目录，跳过 .env 入库检查）"
  fi

  "$PY" - <<'PY'
from pathlib import Path

root = Path(".").resolve()
example = (root / ".env.example").read_text(encoding="utf-8")
for line in example.splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    key, value = stripped.split("=", 1)
    if key.strip() in {"AMAP_MCP_URL", "AMAP_MCP_TOKEN", "AMAP_API_KEY", "LLM_API_KEY"}:
        assert value.strip().strip('"').strip("'") == "", f".env.example 的 {key.strip()} 必须留空"

env_path = root / ".env"
if env_path.is_file():
    secrets = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value and any(tag in key.upper() for tag in ("TOKEN", "KEY", "URL")):
            secrets.append(value)
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", "data", ".pi", "htmlcov", ".ruff_cache", "node_modules", "test-results", "playwright-report", "dist"}
    hits = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.relative_to(root).parts):
            continue
        if path.name in {".env", ".coverage"} or path.suffix in {".pyc", ".pyo"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for secret in secrets:
            if secret in text:
                hits.append(str(path.relative_to(root)))
                break
    assert not hits, f"本地 .env 真实值出现在仓库文件（仅列路径）：{hits}"
    print(f"密钥扫描通过：.env.example 敏感项留空；本地凭证值比对 {len(secrets)} 项、全仓 0 命中")
else:
    print("密钥扫描通过：无本地 .env；.env.example 敏感项留空")
PY
}

# ---------------------------------------------------------------------------
# 执行与汇总
# ---------------------------------------------------------------------------

run_step "1/6 环境检查（.venv / 依赖 / 离线开关）" step_env
run_step "2/6 全量测试 pytest -q" step_pytest
run_step "3/6 旧基线回归 python3 main.py" step_main_baseline
run_step "4/6 离线演示 scripts/demo.py --no-report" step_demo
run_step "5/6 前端构建 + FastAPI/SPA + Playwright 无头冒烟（离线）" step_web_smoke
run_step "6/6 密钥与 .env 安全检查" step_security

section "冒烟汇总"
if [ "${#SUMMARY[@]}" -gt 0 ]; then
  for line in "${SUMMARY[@]}"; do
    printf '  %s\n' "$line"
  done
fi
printf '\n通过 %d 项，失败 %d 项\n' "$PASS_COUNT" "$FAIL_COUNT"

if [ "$FAIL_COUNT" -gt 0 ]; then
  echo "冒烟未通过：请根据上方 [FAIL] 步骤排查。"
  exit 1
fi
echo "冒烟全部通过。"
exit 0
