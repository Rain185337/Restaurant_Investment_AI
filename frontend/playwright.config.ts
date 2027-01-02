import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

/**
 * F11 Playwright E2E + SKILL.md §9 视觉/动效门禁配置。
 *
 * - webServer：启动真实 FastAPI（app.py → uvicorn ria.api.app:app）并托管已构建的
 *   `frontend/dist`；隔离临时 DB / 位置缓存，强制离线（LOCATION_PROVIDER=mock、
 *   RIA_LLM_PROVIDER=none、RIA_REAL_MCP=0、RIA_DATA_MONTH=202609）。
 * - 默认端口 8010（可用 RIA_E2E_PORT 覆盖，避免与本机 8000/5173 冲突）；
 *   `reuseExistingServer: true`：本机已有同端口服务（如 smoke.sh 启动的实例）时直接复用。
 * - 浏览器禁用代理（`--no-proxy-server`），确保所有请求只落到 127.0.0.1，0 外网请求。
 */
const frontendDir = path.dirname(fileURLToPath(import.meta.url));
const projectDir = path.resolve(frontendDir, "..");
const host = "127.0.0.1";
const port = Number(process.env.RIA_E2E_PORT || "8010");
const baseURL = process.env.RIA_E2E_BASE_URL || `http://${host}:${port}`;
const python = process.env.RIA_E2E_PYTHON || path.join(projectDir, ".venv", "bin", "python");
const workDir = mkdtempSync(path.join(tmpdir(), "ria-e2e-"));

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: false,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL,
    browserName: "chromium",
    headless: true,
    viewport: { width: 1440, height: 900 },
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    trace: "off",
    video: "off",
    screenshot: "only-on-failure",
    launchOptions: { args: ["--no-proxy-server"] },
  },
  projects: [{ name: "chromium" }],
  webServer: {
    command: `"${python}" app.py`,
    cwd: projectDir,
    url: `${baseURL}/api/v1/health`,
    reuseExistingServer: true,
    timeout: 120_000,
    stdout: "pipe",
    stderr: "pipe",
    env: {
      RIA_HOST: host,
      RIA_PORT: String(port),
      RIA_DB_PATH: path.join(workDir, "e2e.db"),
      RIA_LOCATION_CACHE_PATH: path.join(workDir, "location_cache.json"),
      LOCATION_PROVIDER: "mock",
      RIA_LLM_PROVIDER: "none",
      RIA_REAL_MCP: "0",
      RIA_DATA_MONTH: "202609",
      RIA_LOCATION_CACHE: "1",
      PYTHONUNBUFFERED: "1",
      NO_PROXY: "127.0.0.1,localhost",
      no_proxy: "127.0.0.1,localhost",
    },
  },
});
