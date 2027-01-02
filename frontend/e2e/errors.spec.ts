import { expect, test } from "@playwright/test";
import { goView, installGuards } from "./helpers";

/**
 * 错误路径 E2E（真实浏览器 + 真实 FastAPI，离线 mock）：
 * 1) 非法统计月份（YYYYMM）中文校验；
 * 2) MCP 不可用（503）中文提示 + 一键切回示例数据（mock）；
 * 3) 非法测算参数（422）中文提示且保留上次有效结果；
 * 4) 未确认草稿版本应用被后端中文拒绝（409，不绕过确认门禁）。
 */
test.describe("错误路径与中文提示", () => {
  test.setTimeout(180_000);

  test("非法月份 / MCP 503 / 参数校验 422 / 未确认应用 409", async ({ page }) => {
    const guards = installGuards(page);
    await page.goto("/");

    // ------------------------------------------------------------------
    // 1) 位置页：非法统计月份 → 行内中文报错
    // ------------------------------------------------------------------
    await goView(page, "点位数据");
    const monthInput = page.getByLabel("统计月份（YYYYMM）");
    await monthInput.fill("202613");
    const monthAlert = page.getByRole("alert").filter({ hasText: "统计月份格式非法" });
    await expect(monthAlert).toBeVisible();
    await expect(monthAlert).toContainText("统计月份");
    await monthInput.fill("202609");
    await expect(monthAlert).toHaveCount(0);

    // 正常载入示例 + 查询快照（供后续测算使用）
    await page.getByRole("button", { name: "载入内置示例候选点" }).click();
    await page.locator(".loc-current-title").filter({ hasText: "示例·建设路社区店" }).waitFor();
    await page.getByRole("button", { name: "查询位置数据" }).click();
    await expect(
      page.locator(".loc-snapshot-card").getByRole("heading", { name: "位置数据快照" }),
    ).toBeVisible();

    // ------------------------------------------------------------------
    // 2) 实时 MCP 模式不可用（RIA_REAL_MCP=0）→ 503 中文提示 + 一键切回 mock
    // ------------------------------------------------------------------
    await page.getByRole("tab", { name: /实时 MCP/ }).click();
    await page.getByLabel("地址 / 商圈 / 关键词").fill("春熙路");
    await page.getByRole("button", { name: "解析候选点位" }).click();
    const mcpBanner = page.getByRole("alert").filter({ hasText: "实时 MCP 不可用" });
    await expect(mcpBanner).toBeVisible();
    await expect(mcpBanner).toContainText("MCP");
    const switchMockBtn = page.getByRole("button", { name: "一键切回示例数据（mock）" });
    await expect(switchMockBtn).toBeVisible();
    await switchMockBtn.click();
    await expect(mcpBanner).toHaveCount(0);
    await expect(page.getByRole("tab", { name: /示例数据（mock/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    // ------------------------------------------------------------------
    // 3) 测算页：面积设为 0 → 422 中文校验错误（保留上次有效结果）
    // ------------------------------------------------------------------
    await goView(page, "测算对比");
    await page.getByRole("button", { name: "使用示例默认方案（快速体验）" }).click();
    const ribbonStatus = page.locator(".calc-ribbon-status");
    await expect(ribbonStatus).toContainText("已与最新参数同步");

    const areaInput = page.getByLabel("面积（㎡）");
    await areaInput.fill("0");
    const calcError = page.getByRole("alert").filter({ hasText: "参数校验未通过" });
    await expect(calcError).toBeVisible();
    await expect(calcError).toContainText("面积（㎡）");
    await areaInput.fill("40");
    await expect(calcError).toHaveCount(0);
    await expect(ribbonStatus).toContainText("已与最新参数同步");

    // ------------------------------------------------------------------
    // 4) 版本历史：保存未确认草稿 → 点击「确认后应用该版本」→ 409 中文拒绝
    // ------------------------------------------------------------------
    await page.getByRole("tab", { name: "保存与多方案对比" }).click();
    const labelInput = page.getByLabel("版本标签（可编辑）");
    await labelInput.fill("待确认草稿");
    const confirmCheckbox = page.getByRole("checkbox", { name: /保存时即确认版本/ });
    if (await confirmCheckbox.isChecked()) await confirmCheckbox.uncheck();
    await page.getByRole("button", { name: "保存为新版本" }).click();
    await expect(
      page
        .getByRole("table", { name: "已保存版本列表" })
        .getByRole("row")
        .filter({ hasText: "待确认草稿" }),
    ).toBeVisible();

    await goView(page, "版本历史");
    await expect(page.getByRole("heading", { name: "版本操作与详情" })).toBeVisible();
    await page.getByRole("button", { name: "确认后应用该版本" }).click();
    const rejected = page.getByRole("alert").filter({ hasText: "应用被拒绝" });
    await expect(rejected).toBeVisible();
    await expect(rejected).toContainText("尚未确认");
    await expect(rejected).toContainText("草稿版本不会绕过确认门禁");

    guards.expectClean({ allowHttpStatus: [409, 422, 503] });
  });
});
