import { expect, test } from "@playwright/test";
import {
  DEMO_SENTENCE,
  MOCK_BADGE,
  expectNoHorizontalOverflow,
  goView,
  installGuards,
  readDownload,
} from "./helpers";

/**
 * 全流程 E2E（真实浏览器 + 真实 FastAPI + 已构建前端 dist，离线 mock）：
 * 对话原句 → 确认待确认（店型）→ 补品牌 → 生成方案 → 2 候选点 mock 查询（mock 徽标）
 * → 社区店模板 + 改月租金自动重算 → 保存 v1（confirmed）
 * → 商场店模板保存 v2（draft）→ 对比 → 回退 v1 生成 v3
 * → 未确认 v3 应用被中文拒绝 → 确认 → 应用
 * → 生成报告并验证真实下载的中文文件名与 Markdown 内容（免责声明 / 无绝对化禁词）。
 */
test.describe("全流程：对话 → 点位 → 测算 → 版本 → 报告真实下载", () => {
  test.setTimeout(180_000);

  test("完整业务闭环与真实中文 Markdown 下载", async ({ page }) => {
    const guards = installGuards(page);
    const toNumber = (text: string): number => Number(text.replace(/[^0-9.-]/g, ""));

    // ------------------------------------------------------------------
    // 1) 对话开户：原句 → 待确认（店型）→ 确认 → 补品牌 → 生成方案
    // ------------------------------------------------------------------
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("一句话，算清这家店");
    await expect(page.locator("footer")).toContainText("不构成投资建议");

    const input = page.getByLabel("输入你的开店需求或回答");
    await input.fill(DEMO_SENTENCE);
    await page.getByRole("button", { name: /^发送/ }).click();

    await expect(page.getByRole("heading", { name: /待确认假设（1 项）/ })).toBeVisible();
    const pendingCard = page.getByRole("group", { name: "待确认假设：店型" });
    await expect(pendingCard).toContainText("AI 推断待确认");
    await expect(pendingCard).toContainText("未经确认不会进入方案、测算与报告");
    await page.getByRole("button", { name: "确认「店型」", exact: true }).click();
    await expect(pendingCard).toHaveCount(0);
    await expect(page.locator('[data-field="store_type"]')).toContainText("已确认");
    await expect(page.locator('[data-field="store_type"]')).toContainText("社区店");

    await input.fill("还没想好品牌");
    await page.getByRole("button", { name: /^发送/ }).click();
    await expect(page.locator(".next-q.done")).toContainText("关键信息已齐全并确认");
    await expect(page.locator('[data-field="brand"]')).toContainText("待定");

    await page.getByRole("button", { name: "生成方案", exact: true }).click();
    await expect(page.getByText("方案已写入工作区")).toBeVisible();
    await expect(page.getByRole("heading", { name: /开店方案/ }).first()).toBeVisible();
    await expect(page.locator("#dialogueResultTitle")).toContainText("成都春熙路");

    // ------------------------------------------------------------------
    // 2) 点位与位置数据：2 候选点 mock 查询（mock 徽标 + 口径提示）
    // ------------------------------------------------------------------
    await goView(page, "点位数据");
    await page.getByRole("button", { name: "载入内置示例候选点" }).click();
    const siteCards = page.locator("article.loc-site-card");
    await expect(siteCards).toHaveCount(2);
    await expect(page.getByText(MOCK_BADGE).first()).toBeVisible();
    await expect(page.getByText("指数不是人数").first()).toBeVisible();

    const communityCard = siteCards.filter({ hasText: "示例·建设路社区店" });
    const mallCard = siteCards.filter({ hasText: "示例·春熙路商圈商场店" });

    // 社区店候选点查询（载入示例后第一个候选点默认已设为当前点位）
    const selectSite = async (card: typeof communityCard): Promise<void> => {
      const btn = card.getByRole("button", { name: /设为当前点位|当前点位/ });
      if (((await btn.innerText()) || "").includes("设为")) await btn.click();
    };
    await selectSite(communityCard);
    await expect(page.locator(".loc-current-title")).toContainText("示例·建设路社区店");
    await page.getByRole("button", { name: "查询位置数据" }).click();
    const snapshotCard = page.locator(".loc-snapshot-card");
    await expect(snapshotCard.getByRole("heading", { name: "位置数据快照" })).toBeVisible();
    await expect(snapshotCard).toContainText("示例·建设路社区店");
    await expect(snapshotCard.getByText(MOCK_BADGE).first()).toBeVisible();
    await expect(snapshotCard).toContainText("指数不是人数");
    await expect(snapshotCard).toContainText("月均非实时");
    // 客群画像图表与口径
    await expect(snapshotCard.getByRole("heading", { name: "客群规模与统计口径" })).toBeVisible();
    await expect(snapshotCard.getByRole("img", { name: /年龄分布（常驻客群）：横向占比条图/ })).toBeVisible();
    await expect(snapshotCard.getByRole("img", { name: /性别分布（常驻客群）：横向占比条图/ })).toBeVisible();
    // 客流 Tab：日型柱状图 + 24 小时折线
    await snapshotCard.getByRole("tab", { name: "日型与小时客流" }).click();
    await expect(snapshotCard.getByRole("img", { name: /日型客流指数柱状图/ })).toBeVisible();
    await expect(snapshotCard.getByRole("img", { name: /24 小时月均客流指数折线图/ })).toBeVisible();
    // 竞争与可达圈 Tab：分区口径提示 + 出行方式
    await snapshotCard.getByRole("tab", { name: "竞争供给与可达圈" }).click();
    await expect(snapshotCard).toContainText("点位数量可能包含同一商场分区");
    await expect(snapshotCard).toContainText("步行");
    await expect(snapshotCard).toContainText("可达圈");
    // 数据来源 Tab
    await snapshotCard.getByRole("tab", { name: "数据来源" }).click();
    await expect(snapshotCard).toContainText("数据来源");
    await expect(snapshotCard).toContainText("示例数据");

    // 商场店候选点查询（第 2 个候选点）
    await selectSite(mallCard);
    await expect(page.locator(".loc-current-title")).toContainText("示例·春熙路商圈商场店");
    await page.getByRole("button", { name: "查询位置数据" }).click();
    await expect(snapshotCard.getByRole("heading", { name: "位置数据快照" })).toBeVisible();
    await expect(snapshotCard).toContainText("示例·春熙路商圈商场店");
    await expect(snapshotCard.getByText(MOCK_BADGE).first()).toBeVisible();
    // 切回社区店（v1 用社区店；mock 数据下净利为正）
    await selectSite(communityCard);
    await expect(page.locator(".loc-current-title")).toContainText("示例·建设路社区店");
    await page.getByRole("button", { name: "查询位置数据" }).click();
    await expect(snapshotCard).toContainText("示例·建设路社区店");

    // ------------------------------------------------------------------
    // 3) 测算：套用社区店模板 → 改月租金自动重算（净利 +300） → 保存 v1 confirmed
    // ------------------------------------------------------------------
    await goView(page, "测算对比");
    await expect(page.getByRole("heading", { name: "测算与方案对比", level: 2 })).toBeVisible();
    await page.getByLabel("选择场景模板").selectOption("community");
    await page.getByRole("button", { name: "套用模板参数（可继续编辑）" }).click();
    await expect(page.getByRole("button", { name: /已套用模板：社区店/ })).toBeVisible();

    const ribbonStatus = page.locator(".calc-ribbon-status");
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    const profitLocator = page.locator(".calc-kpi", { hasText: "月净利（中性）" }).locator(".v");
    await expect(profitLocator).not.toHaveText("—");
    const profitBefore = toNumber(await profitLocator.innerText());
    expect(Number.isFinite(profitBefore)).toBeTruthy();

    // 展开「月度经营」分组并修改月租金 5500 → 5200
    await page.getByRole("button", { name: /^月度经营/ }).click();
    const rentInput = page.getByLabel("月租金（元/月）");
    await expect(rentInput).toHaveValue("5500");
    await rentInput.fill("5200");
    await expect
      .poll(async () => toNumber(await profitLocator.innerText()), { timeout: 15_000 })
      .toBeCloseTo(profitBefore + 300, 0);
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    const profitAfter = toNumber(await profitLocator.innerText());
    expect(Math.abs(profitAfter - profitBefore - 300)).toBeLessThan(0.6);

    // 保存 v1（保存时即确认）
    await page.getByRole("tab", { name: "保存与多方案对比" }).click();
    await page.getByLabel("版本标签（可编辑）").fill("社区店方案（调租金）");
    await page.getByRole("checkbox", { name: /保存时即确认版本/ }).check();
    await page.getByRole("button", { name: "保存为新版本" }).click();
    const versionsTable = page.getByRole("table", { name: "已保存版本列表" });
    const v1Row = versionsTable.getByRole("row").filter({ hasText: "社区店方案（调租金）" });
    await expect(v1Row).toBeVisible();
    await expect(v1Row).toContainText("v1");
    await expect(v1Row).toContainText("已确认");

    // ------------------------------------------------------------------
    // 4) 商场店模板 → 保存 v2 draft → 对比 v1/v2
    // ------------------------------------------------------------------
    await goView(page, "点位数据");
    await expect(snapshotCard).toContainText("示例·建设路社区店");
    await selectSite(mallCard);
    await expect(page.locator(".loc-current-title")).toContainText("示例·春熙路商圈商场店");
    await page.getByRole("button", { name: "查询位置数据" }).click();
    await expect(snapshotCard).toContainText("示例·春熙路商圈商场店");

    await goView(page, "测算对比");
    await page.getByLabel("选择场景模板").selectOption("mall");
    await page.getByRole("button", { name: "套用模板参数（可继续编辑）" }).click();
    await expect(page.getByRole("button", { name: /已套用模板：商场店/ })).toBeVisible();
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    // R4：商场店模板初始投入 315,000 > 预算 300,000 → 规则表含 budget_over
    await expect(page.getByText("budget_over").first()).toBeVisible();

    await page.getByRole("tab", { name: "保存与多方案对比" }).click();
    await page.getByLabel("版本标签（可编辑）").fill("商场店方案");
    const confirmCheckbox = page.getByRole("checkbox", { name: /保存时即确认版本/ });
    if (await confirmCheckbox.isChecked()) await confirmCheckbox.uncheck();
    await page.getByRole("button", { name: "保存为新版本" }).click();
    const v2Row = versionsTable.getByRole("row").filter({ hasText: "商场店方案" });
    await expect(v2Row).toBeVisible();
    await expect(v2Row).toContainText("v2");
    await expect(v2Row).toContainText("草稿");

    // 对比 v1 / v2（默认勾选最近 2 个已保存版本）
    await expect(page.getByText("已选择 2 个版本（2–3 个）")).toBeVisible();
    await page.getByRole("button", { name: "生成对比" }).click();
    await expect(page.getByRole("heading", { name: "对比结果" })).toBeVisible();
    await expect(page.getByText("较基准差值").first()).toBeVisible();
    await expect(page.getByText("（基准）").first()).toBeVisible();
    await expect(page.locator(".comparison-panel")).toContainText("不构成投资建议");

    // ------------------------------------------------------------------
    // 5) 版本历史：回退 v1 生成 v3 → 未确认应用被拒 → 确认 → 应用
    // ------------------------------------------------------------------
    await goView(page, "版本历史");
    const timeline = page.getByRole("list", { name: "版本演化时间轴" });
    const timelineNodes = timeline.locator(".hist-node");
    const nodeNo = (no: string) =>
      timelineNodes.filter({ has: page.locator(".hist-node-no", { hasText: new RegExp(`^${no}$`) }) });
    await expect(timelineNodes).toHaveCount(2);
    const v1Node = nodeNo("v1");
    await expect(v1Node).toContainText("社区店方案（调租金）");
    await expect(v1Node).toContainText("已确认");
    await v1Node.click();
    const detailCard = page.locator(".card", {
      has: page.getByRole("heading", { name: "版本操作与详情" }),
    });
    await expect(detailCard).toContainText("v1");
    await page.getByRole("button", { name: "回退到该版本（生成新版本）" }).click();

    await expect(timelineNodes).toHaveCount(3);
    const v3Node = nodeNo("v3");
    await expect(v3Node).toContainText("回退来源：v1");
    await expect(v3Node).toContainText("草稿");
    // 历史版本全部保留（v1 仍已确认、v2 仍草稿）
    await expect(v1Node).toContainText("已确认");
    await expect(nodeNo("v2")).toContainText("商场店方案");
    await expect(nodeNo("v2")).toContainText("草稿");
    await expect(detailCard).toContainText("父子链");
    await expect(detailCard).toContainText("v1 → v3");

    // 草稿 v3 应用 → 中文拒绝
    await page.getByRole("button", { name: "确认后应用该版本" }).click();
    const rejection = page.getByRole("alert").filter({ hasText: "应用被拒绝：未确认版本不可应用" });
    await expect(rejection).toBeVisible();
    await expect(rejection).toContainText("尚未确认");
    await expect(rejection).toContainText("请先确认版本后再应用");
    await expect(detailCard).toContainText("草稿");

    // 确认 → 应用
    await page.getByRole("button", { name: "确认该版本" }).click();
    await expect(detailCard.getByText("已确认", { exact: true }).first()).toBeVisible();
    await page.getByRole("button", { name: "确认后应用该版本" }).click();
    await expect(detailCard.getByText("已应用", { exact: true }).first()).toBeVisible();
    await expect(v3Node).toContainText("已应用");

    // ------------------------------------------------------------------
    // 6) 报告：选择 v3 → 生成 → 章节/合规文案 → 真实下载中文文件名 + 内容
    // ------------------------------------------------------------------
    await goView(page, "报告");
    const controls = page.locator('section[aria-label="报告生成控制"]');
    const sourceSelect = page.getByLabel("选择报告来源");
    const v3OptionValue = await sourceSelect
      .locator("option")
      .evaluateAll((options) => {
        const match = options.find((option) => /v3/.test(option.textContent || ""));
        return match ? (match as HTMLOptionElement).value : "";
      });
    expect(v3OptionValue, "报告来源应包含 v3 版本").not.toBe("");
    await sourceSelect.selectOption(v3OptionValue);
    await controls.getByRole("button", { name: "生成报告" }).click();

    const reportHero = page.locator(".report-hero");
    await expect(reportHero).toBeVisible();
    await expect(reportHero.getByRole("heading", { level: 2 })).toContainText("投资分析报告");
    await expect(reportHero.getByText(MOCK_BADGE).first()).toBeVisible();
    await expect(reportHero).toContainText("示例默认值（成本参数未核对）");
    await expect(reportHero).toContainText("不构成投资建议");
    await expect(reportHero).toContainText("指数不是人数");
    const filenameCode = reportHero.locator("code.report-filename");
    const filename = (await filenameCode.innerText()).trim();
    expect(filename).toMatch(/^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$/);

    const reportBody = page.locator(".report-body");
    for (const heading of [
      "关键指标",
      "风险清单",
      "最值得先核实的三件事",
      "数据来源附录",
      "假设清单",
      "免责声明",
    ]) {
      await expect(reportBody.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    }
    await expect(reportBody).toContainText("不构成投资建议");
    await expect(reportBody).toContainText("COST_DEFAULTS_USED");
    // 报告目录（Scroll-Spy）
    const toc = page.getByRole("navigation", { name: "报告章节目录" });
    await expect(toc).toContainText("关键指标");
    await expect(toc).toContainText("免责声明");

    // 真实下载：浏览器收到 download 事件，中文文件名 + Markdown 内容合规
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "下载 Markdown 报告" }).click();
    const download = await downloadPromise;
    const suggested = download.suggestedFilename();
    expect(suggested).toBe(filename);
    expect(suggested).toMatch(/^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$/);
    const markdown = await readDownload(download);
    expect(markdown.length).toBeGreaterThan(500);
    for (const keyword of [
      "不构成投资建议",
      "免责声明",
      "示例数据",
      "指数不是人数",
      "非实时",
      "最值得先核实的三件事",
      "数据来源",
      "假设",
      "COST_DEFAULTS_USED",
    ]) {
      expect(markdown, `下载 Markdown 缺少：${keyword}`).toContain(keyword);
    }
    for (const word of ["保证", "稳赚", "一定赚钱", "肯定赚", "包赚", "必然", "绝对"]) {
      expect(markdown, `下载 Markdown 出现绝对化禁词：${word}`).not.toContain(word);
    }

    await expectNoHorizontalOverflow(page, "全流程结束（报告页）");
    // 预期内的业务错误响应：对话生成方案时快照未选导致的 422 校验、草稿版本应用被拒 409
    guards.expectClean({ allowHttpStatus: [409, 422] });
  });
});
