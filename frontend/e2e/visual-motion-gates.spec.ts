import fs from "node:fs";
import path from "node:path";
import { gzipSync } from "node:zlib";
import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalOverflow, goView, installGuards } from "./helpers";

/**
 * SKILL.md §9 验收门 A–F（真实浏览器 + 已构建 frontend/dist）：
 * - 桌面 1440×900 与移动 390×844 全 5 视图：0 横向溢出、0 console error、0 pageerror、0 外网请求；
 * - 截图存证（frontend/test-results/screenshots/<宽度>/<视图>.png）；
 * - prefers-reduced-motion: reduce 下 [data-reveal] 全部 opacity==1（无半透明残留）；
 * - 全键盘 Tab / Enter / Escape 可操作；
 * - 构建产物首屏 JS gzip < 200KB。
 */

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
] as const;

const SHOTS_DIR = path.resolve(process.cwd(), "test-results", "screenshots");

const VIEWS: {
  label: "对话开户" | "点位数据" | "测算对比" | "报告" | "版本历史";
  file: string;
  heading: string;
  level: 1 | 2;
}[] = [
  { label: "对话开户", file: "dialogue", heading: "一句话，算清这家店", level: 1 },
  { label: "点位数据", file: "location", heading: "点位与位置数据", level: 2 },
  { label: "测算对比", file: "calc", heading: "测算与方案对比", level: 2 },
  { label: "报告", file: "report", heading: "投资分析报告", level: 2 },
  { label: "版本历史", file: "history", heading: "版本历史", level: 2 },
];

async function saveScreenshot(page: Page, vpName: string, file: string): Promise<void> {
  const dir = path.join(SHOTS_DIR, vpName);
  fs.mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, `${file}.png`), fullPage: true });
}

for (const vp of VIEWPORTS) {
  test(`视觉与离线门禁：${vp.width}×${vp.height} 全 5 视图无溢出 / 0 console error / 0 外网请求`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    const guards = installGuards(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    for (const view of VIEWS) {
      if (view.label !== "对话开户") {
        await goView(page, view.label);
      }
      const heading = page.getByRole("heading", { level: view.level, name: view.heading }).first();
      await expect(heading).toBeVisible();
      await page.waitForTimeout(120);
      await expectNoHorizontalOverflow(page, `${vp.width}×${vp.height} ${view.label}`);
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      expect(scrollWidth).toBeLessThanOrEqual(vp.width + 1);
      await saveScreenshot(page, vp.name, view.file);
    }

    guards.expectClean();
  });
}

test("动效门禁：prefers-reduced-motion: reduce 下 [data-reveal] 全部 opacity==1", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const guards = installGuards(page);
  await page.goto("/");
  await goView(page, "点位数据");

  // 载入示例并查询快照，渲染带 data-reveal 的 SectionReveal 区块
  await page.getByRole("button", { name: "载入内置示例候选点" }).click();
  await page.locator(".loc-current-title").filter({ hasText: "示例·建设路社区店" }).waitFor();
  await page.getByRole("button", { name: "查询位置数据" }).click();
  await expect(
    page.locator(".loc-snapshot-card").getByRole("heading", { name: "位置数据快照" }),
  ).toBeVisible();

  const reveal = page.locator("[data-reveal]");
  await expect(reveal.first()).toBeAttached();
  const count = await reveal.count();
  expect(count).toBeGreaterThan(0);
  const opacities = await reveal.evaluateAll((nodes) =>
    nodes.map((node) => getComputedStyle(node).opacity),
  );
  for (const opacity of opacities) {
    expect(Number(opacity)).toBe(1);
  }
  // 光场漂移动画在 reduced-motion 下也应为 none
  const glowAnimation = await page
    .locator(".glow i")
    .first()
    .evaluate((node) => getComputedStyle(node).animationName)
    .catch(() => "none");
  expect(glowAnimation === "none" || glowAnimation === "").toBeTruthy();
  guards.expectClean();
});

test("键盘门禁：Tab 聚焦可达，Enter / Escape 可操作且不产生错误", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const guards = installGuards(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  await page.keyboard.press("Tab");
  const firstFocus = await page.evaluate(() => ({
    tag: document.activeElement?.tagName || "",
    text: (document.activeElement?.textContent || "").trim(),
  }));
  expect(firstFocus.tag).not.toBe("BODY");
  expect(firstFocus.tag).not.toBe("");

  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  // 焦点仍在可交互元素内
  const laterFocus = await page.evaluate(() => document.activeElement?.tagName || "");
  expect(laterFocus).not.toBe("");
  await expect(page.getByRole("navigation", { name: "流程导航" })).toBeVisible();
  guards.expectClean();
});

test("性能门禁：构建产物首屏 JS gzip < 200KB 且无外链资源", async () => {
  const distDir = path.resolve(process.cwd(), "dist");
  const indexHtml = fs.readFileSync(path.join(distDir, "index.html"), "utf-8");
  expect(indexHtml).not.toMatch(/https?:\/\//i);
  const assetsDir = path.join(distDir, "assets");
  const jsFiles = fs.readdirSync(assetsDir).filter((name) => name.endsWith(".js"));
  expect(jsFiles.length).toBeGreaterThan(0);
  let totalGzip = 0;
  for (const name of jsFiles) {
    const raw = fs.readFileSync(path.join(assetsDir, name));
    totalGzip += gzipSync(raw, { level: 9 }).length;
  }
  expect(totalGzip).toBeLessThan(200 * 1024);
  // 打印便于验收记录
  console.log(`首屏 JS gzip 合计：${(totalGzip / 1024).toFixed(2)} KB`);
});
