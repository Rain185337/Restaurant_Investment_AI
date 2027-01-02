import { expect, type Download, type Page } from "@playwright/test";
import fs from "node:fs";

/** 离线护栏：仅允许本机（127.0.0.1 / localhost）请求；任何外网请求都会被记录并中止。 */
export interface OfflineGuards {
  consoleErrors: string[];
  pageErrors: string[];
  externalRequests: string[];
  /** 断言 0 console error / 0 pageerror / 0 外网请求（可放行预期内的 HTTP 业务错误） */
  expectClean: (options?: { allowHttpStatus?: Array<401 | 404 | 409 | 422 | 503> }) => void;
}

const LOCAL_HOSTS = new Set(["127.0.0.1", "localhost", "[::1]"]);

/**
 * 安装离线与错误护栏：
 * - 拦截任何非本机请求并记录（验证 0 外网请求 / 无 CDN / 无埋点）；
 * - 收集 console error 与 pageerror；
 * - 主动触发的业务错误（409/422/503）在 Chromium 会以
 *   「Failed to load resource: ...」进入 console，可通过 allowHttpStatus 精确放行。
 */
export function installGuards(page: Page): OfflineGuards {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const externalRequests: string[] = [];

  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => {
    pageErrors.push(error.message || String(error));
  });
  page.on("request", (request) => {
    const url = request.url();
    if (!/^https?:/i.test(url)) return;
    const hostname = new URL(url).hostname;
    if (!LOCAL_HOSTS.has(hostname)) externalRequests.push(url);
  });
  void page
    .route("**/*", (route) => {
      const url = route.request().url();
      if (!/^https?:/i.test(url)) return route.continue();
      const hostname = new URL(url).hostname;
      if (LOCAL_HOSTS.has(hostname)) return route.continue();
      externalRequests.push(url);
      return route.abort();
    })
    .catch(() => undefined);

  return {
    consoleErrors,
    pageErrors,
    externalRequests,
    expectClean: (options = {}) => {
      const allowed = options.allowHttpStatus ?? [];
      const statusPattern = allowed.length
        ? new RegExp(
            `Failed to load resource: the server responded with a status of (${allowed.join("|")})\\b`,
          )
        : null;
      const unexpectedConsole = consoleErrors.filter(
        (message) => !(statusPattern && statusPattern.test(message)),
      );
      expect(unexpectedConsole, `console error: ${unexpectedConsole.join(" | ")}`).toEqual([]);
      expect(pageErrors, `pageerror: ${pageErrors.join(" | ")}`).toEqual([]);
      expect(externalRequests, `外网请求: ${externalRequests.join(" | ")}`).toEqual([]);
    },
  };
}

/** 顶部 5 步导航（按中文标签点击视图） */
export async function goView(
  page: Page,
  label: "对话开户" | "点位数据" | "测算对比" | "报告" | "版本历史",
): Promise<void> {
  const nav = page.getByRole("navigation", { name: "流程导航" });
  await nav.getByRole("button", { name: new RegExp(label) }).click();
  await expect(nav.getByRole("button", { name: new RegExp(label) })).toHaveAttribute(
    "aria-current",
    "page",
  );
}

/** 直接点击顶部「生成报告」快捷 CTA（非流程导航内的按钮） */
export async function clickTopReportCta(page: Page): Promise<void> {
  await page.locator("header.nav").getByRole("button", { name: "生成报告" }).click();
}

/** 断言页面没有横向溢出（桌面 1440×900 / 移动 390×844 通用） */
export async function expectNoHorizontalOverflow(page: Page, label = ""): Promise<void> {
  const metrics = await page.evaluate(() => {
    const doc = document.documentElement;
    const body = document.body;
    return {
      innerWidth: window.innerWidth,
      docScrollWidth: doc.scrollWidth,
      docClientWidth: doc.clientWidth,
      bodyScrollWidth: body.scrollWidth,
      bodyClientWidth: body.clientWidth,
    };
  });
  expect(
    metrics.docScrollWidth,
    `${label} 页面横向溢出（documentElement.scrollWidth=${metrics.docScrollWidth} > clientWidth=${metrics.docClientWidth}）`,
  ).toBeLessThanOrEqual(metrics.docClientWidth + 1);
  expect(
    metrics.bodyScrollWidth,
    `${label} body 横向溢出（${metrics.bodyScrollWidth} > ${metrics.bodyClientWidth}）`,
  ).toBeLessThanOrEqual(metrics.bodyClientWidth + 1);
  expect(metrics.innerWidth).toBeGreaterThan(0);
}

/** 读取真实下载文件内容（Playwright download.path） */
export async function readDownload(download: Download): Promise<string> {
  const filePath = await download.path();
  expect(filePath, "下载文件路径为空").toBeTruthy();
  return fs.readFileSync(filePath as string, "utf-8");
}

/** 站点固定合规文案（页脚可见，界面与报告均须透出） */
export const FOOTER_COMPLIANCE =
  "示例数据（mock，离线）· 指数不是人数 · 月均数据非实时 · 本工具与生成报告均不构成投资建议";

export const MOCK_BADGE = "示例数据（mock，非实时）";
export const DEMO_SENTENCE =
  "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，第一次开店，我自己看店，不想冒太大风险";

export const FORBIDDEN_ABSOLUTE_WORDS = [
  "保证",
  "稳赚",
  "一定赚钱",
  "肯定赚",
  "包赚",
  "必然",
  "绝对",
];
