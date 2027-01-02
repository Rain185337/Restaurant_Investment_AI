import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, goView, installGuards } from "./helpers";

/**
 * P0 / P1 / P2 决策链路 E2E（真实浏览器 + 真实 FastAPI，离线 mock）：
 * - P0：位置特征诊断 + 多点位横向相对校准（peer_relative）+ 招商口径核验 + 三层门禁 / 逆向底线；
 * - P1：实地踩点硬伤一票否决（PROPERTY_COMPLIANCE_BLOCK）+ 双渠道 / 产能封顶 / 淡旺季 / 蒙特卡洛；
 * - P2：多点位批量筛选（帕累托前沿 / 雷达 / 踩点优先级 / 谈判筹码）
 *       + 租约与加盟合同生命周期（NPV / IRR / 覆盖比 / 空烧 / 峰值资金需求）
 *       + 投后实绩录入 → 四维瀑布图 → 实绩转「我的真实参考店」→ 返回测算页校准。
 */
test.describe("P0 / P1 / P2 决策链路", () => {
  test.setTimeout(240_000);

  test("位置诊断/核验 → 实地踩点硬伤 → 双渠道/淡旺季/蒙特卡洛 → 批量筛选/合同/投后实绩", async ({
    page,
  }) => {
    const guards = installGuards(page);

    // ------------------------------------------------------------------
    // 0) 快速体验示例方案 → 查询社区店 mock 快照（提供位置驱动营收）
    // ------------------------------------------------------------------
    await page.goto("/");
    await goView(page, "测算对比");
    await expect(page.getByRole("heading", { name: "还没有可测算的开店方案" })).toBeVisible();
    await page.getByRole("button", { name: "使用示例默认方案（快速体验）" }).click();
    await expect(page.getByRole("heading", { name: "测算与方案对比", level: 2 })).toBeVisible();
    await expect(page.locator(".calc-ribbon")).toBeVisible();

    await goView(page, "点位数据");
    await page.getByRole("button", { name: "载入内置示例候选点" }).click();
    await page.locator(".loc-current-title").filter({ hasText: "示例·建设路社区店" }).waitFor();
    await page.getByRole("button", { name: "查询位置数据" }).click();
    const snapshotCard = page.locator(".loc-snapshot-card");
    await expect(snapshotCard.getByRole("heading", { name: "位置数据快照" })).toBeVisible();
    await expect(snapshotCard).toContainText("示例·建设路社区店");

    // ------------------------------------------------------------------
    // 1) P0：位置特征诊断 / peer 横向校准 / 招商口径核验 / 三层门禁与逆向底线
    // ------------------------------------------------------------------
    await goView(page, "测算对比");
    const ribbonStatus = page.locator(".calc-ribbon-status");
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    const profitKpi = page.locator(".calc-kpi", { hasText: "月净利（中性）" }).locator(".v");
    await expect(profitKpi).not.toHaveText("—");

    // P0 位置特征诊断（P0-2 / P0-3）
    await page.getByRole("button", { name: /P0 位置特征诊断（决策链路）/ }).click();
    const p0Table = page.getByRole("table", { name: "P0 位置特征诊断" });
    await expect(p0Table).toBeVisible();
    await expect(p0Table).toContainText("客群-品类匹配度");
    await expect(p0Table).toContainText("餐饮价格带匹配");
    await expect(p0Table).toContainText("竞争供需与集聚阶段");
    await expect(p0Table).toContainText("小时采样不足");

    // P0-1 多点位横向相对校准（estimate_batch → peer_relative）
    await page.getByRole("checkbox", { name: /启用多点位横向相对校准/ }).check();
    const peerTable = page.getByRole("table", { name: "多点位横向相对校准对比" });
    await expect(peerTable).toBeVisible();
    await expect(peerTable).toContainText("半校准");
    await expect(peerTable).toContainText("示例·春熙路商圈商场店");
    await expect(
      page.getByRole("heading", { name: /多点位横向对比（estimate_batch → peer_relative 半校准）/ }),
    ).toBeVisible();

    // P0-4 招商口径核验（照妖镜）
    await page.getByRole("button", { name: /招商口径核验（P0-4/ }).click();
    await page.getByLabel("招商宣称月营收（可选）").fill("300000");
    const claimTable = page.getByRole("table", { name: "招商宣称口径核验" });
    await expect(claimTable).toBeVisible();
    await expect(claimTable).toContainText("明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）");
    await expect(claimTable).toContainText("隐含月坪效");
    await expect(page.getByRole("heading", { name: "招商口径核验（照妖镜）" })).toBeVisible();

    // 三层决策门禁 + 逆向底线与安全边际
    const gate = page.locator(".decision-gate");
    await expect(gate.getByRole("heading", { name: "三层决策门禁" })).toBeVisible();
    await expect(gate).toContainText("红线拦截");
    await expect(gate).toContainText("可谈判优化");
    await expect(gate).toContainText("前置核实");
    const reverseCard = page.locator(".card", {
      has: page.getByRole("heading", { name: "逆向底线与安全边际" }),
    });
    await expect(reverseCard).toContainText("最高可承受月租金");
    await expect(reverseCard).toContainText("需降租金额 / 比例");
    await expect(reverseCard).toContainText("目标回本所需最低日客流");
    await expect(reverseCard).toContainText("客流安全边际");
    await expect(reverseCard).toContainText("低谷期现金存活月数（流动资金 / 含预算缓冲）");

    // ------------------------------------------------------------------
    // 2) P1-3 实地踩点：不可整改硬伤 → 🔴 红线拦截预览 → 保存 → 测算与门禁透出
    // ------------------------------------------------------------------
    await goView(page, "点位数据");
    await expect(snapshotCard.getByRole("heading", { name: "位置数据快照" })).toBeVisible();
    const auditToggle = page.getByRole("button", { name: /实地踩点回填（P1-3/ });
    await auditToggle.click();
    await page.getByLabel(/正规消防与产权清晰/).selectOption("fail_blocking");
    await page.getByLabel(/视线锥体/).selectOption("4");
    await page.getByLabel(/人流主动线顺路侧/).selectOption("4");
    await page.getByLabel(/面宽与无阶梯障碍/).selectOption("4");
    await page.getByLabel(/阳面\/舒适侧/).selectOption("4");
    await page.getByLabel(/日均有效过路客流/).fill("4200");

    const blockedBanner = page.getByRole("alert").filter({ hasText: "红线拦截预览：PROPERTY_COMPLIANCE_BLOCK" });
    await expect(blockedBanner).toBeVisible();
    await expect(blockedBanner).toContainText("不可整改物业硬伤（一票否决）");
    await expect(blockedBanner).toContainText("正规消防与产权清晰");
    await expect(page.locator(".loc-audit-preview")).toContainText("微观曝光评分：得分 4（1~5）→ 系数 1.08");
    await expect(page.locator(".loc-audit-preview")).toContainText("实地客流校准（field_audit）");

    await page.getByRole("button", { name: "保存实地踩点回填并应用到当前快照" }).click();
    await expect(auditToggle).toContainText("🔴 硬伤拦截");

    await goView(page, "测算对比");
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    const p1AuditTable = page.getByRole("table", { name: "P1 诊断：产能上限、双渠道与实地踩点" });
    await expect(p1AuditTable).toBeVisible();
    await expect(p1AuditTable).toContainText("物业硬件核查");
    await expect(p1AuditTable).toContainText("不可整改硬伤（一票否决）");
    await expect(p1AuditTable).toContainText("PROPERTY_COMPLIANCE_BLOCK → 🔴 红线拦截");
    await expect(p1AuditTable).toContainText("微观曝光评分");
    await page.getByRole("button", { name: /风险清单（决策门禁输入）/ }).click();
    await expect(page.getByRole("table", { name: "风险清单" })).toContainText("PROPERTY_COMPLIANCE_BLOCK");

    // 清空实地踩点回填（恢复无硬伤状态）
    await goView(page, "点位数据");
    const auditToggle2 = page.getByRole("button", { name: /实地踩点回填（P1-3/ });
    await auditToggle2.click();
    await page.getByRole("button", { name: "清空实地踩点回填" }).click();
    await expect(auditToggle2).not.toContainText("🔴 硬伤拦截");

    // ------------------------------------------------------------------
    // 3) P1-1 / P1-2：双渠道 + 产能封顶 + 淡旺季 + 蒙特卡洛概率压力测试
    // ------------------------------------------------------------------
    await goView(page, "测算对比");
    await page.getByRole("tab", { name: "概率压力与合同" }).click();
    await expect(page.getByText("P1 / P2-2 高级开关默认关闭")).toBeVisible();
    await page.getByRole("checkbox", { name: /启用双渠道营收与成本联动/ }).check();
    await page.getByRole("checkbox", { name: /启用产能上限封顶/ }).check();
    await page.getByRole("checkbox", { name: /启用淡旺季 12 个月季节系数/ }).check();
    await expect(ribbonStatus).toContainText("已与最新参数同步");

    // 蒙特卡洛：概率指标表 + 3 张分布直方图
    const mcTable = page.getByRole("table", { name: "蒙特卡洛概率指标" });
    await expect(mcTable).toBeVisible();
    await expect(mcTable).toContainText("稳态月净利 P10 / P50 / P90");
    await expect(mcTable).toContainText("首年累计经营亏损概率");
    await expect(mcTable).toContainText("首年流动资金击穿概率");
    await expect(page.getByText(/蒙特卡洛模拟（2000 次，seed=/)).toBeVisible();
    await expect(page.getByRole("img", { name: /稳态月净利分布直方图/ })).toBeVisible();
    await expect(page.getByRole("img", { name: /首年累计经营利润分布直方图/ })).toBeVisible();
    await expect(
      page.getByRole("img", { name: /回本周期分布（可回本样本）直方图/ }),
    ).toBeVisible();

    // 淡旺季 + 爬坡期现金流时间轴（P1-1）
    await expect(
      page.getByRole("heading", { name: "淡旺季与爬坡期现金流时间轴（P1-1）" }),
    ).toBeVisible();
    const timelineTable = page.getByRole("table", { name: "淡旺季现金流指标" });
    await expect(timelineTable).toBeVisible();
    await expect(timelineTable).toContainText("含爬坡 + 淡旺季累计回本");
    await expect(timelineTable).toContainText("最大累计经营现金缺口");
    await expect(page.locator(".calc-point-line").first()).toContainText("含淡旺季累计回本");
    await expect(
      page.getByRole("img", { name: /淡旺季 \+ 爬坡期累计现金流：累计净现金流折线图/ }),
    ).toBeVisible();

    // ------------------------------------------------------------------
    // 4) P2-2：租约与加盟合同生命周期（NPV / IRR / 覆盖比 / 空烧 / 峰值资金需求）
    // ------------------------------------------------------------------
    await page.getByRole("checkbox", { name: /启用租约生命周期（lease_contract）/ }).check();
    await page.getByRole("checkbox", { name: /启用加盟合同体检（franchise_contract）/ }).check();
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    await expect(page.getByRole("heading", { name: "合同生命周期结果（P2-2）" })).toBeVisible();
    for (const label of [
      "NPV（净现值）",
      "年化 IRR",
      "租期覆盖比",
      "开业前空烧",
      "峰值资金需求",
      "生命周期真实回本",
    ]) {
      await expect(page.locator(".calc-lifecycle-result").getByText(label, { exact: true })).toBeVisible();
    }
    const lifecycleTable = page.getByRole("table", { name: "租约与加盟合同生命周期结果" });
    await expect(lifecycleTable).toBeVisible();
    await expect(lifecycleTable).toContainText("租期 / 装修期 / 免租期（月）");
    await expect(lifecycleTable).toContainText("NPV / 年化 IRR");

    // ------------------------------------------------------------------
    // 5) P2-1：多候选点位一键批量筛选（帕累托前沿 + 雷达 + 踩点优先级 + 谈判筹码）
    // ------------------------------------------------------------------
    await page.getByRole("tab", { name: "多点位批量筛选" }).click();
    const picker = page.getByRole("group", { name: "选择 2–10 个候选点位进行批量筛选" });
    await expect(picker).toBeVisible();
    await expect(picker.getByRole("button")).toHaveCount(2);
    await page.getByRole("button", { name: "运行多候选点位批量筛选" }).click();
    await expect(page.getByRole("heading", { name: /候选点综合筛选排名（门禁优先字典序）/ })).toBeVisible();
    const rankingTable = page.getByRole("table", { name: "候选点综合筛选排名" });
    await expect(rankingTable).toBeVisible();
    await expect(rankingTable).toContainText("示例·建设路社区店");
    await expect(rankingTable).toContainText("示例·春熙路商圈商场店");
    await expect(page.getByRole("heading", { name: "帕累托前沿（初始投入 vs 稳态月净利）" })).toBeVisible();
    await expect(page.getByRole("img", { name: /多候选点位帕累托散点图/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "TOP 3 候选点四维评分雷达" })).toBeVisible();
    await expect(page.getByRole("img", { name: /TOP \d+ 候选点四维评分雷达图/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "实地踩点优先级清单" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "谈判筹码", exact: true })).toBeVisible();
    await expect(page.locator(".calc-negotiation-grid")).toContainText("谈判筹码");
    await expect(page.getByText("条件式优先级参考", { exact: false }).first()).toBeVisible();

    // ------------------------------------------------------------------
    // 6) 保存版本 → P2-3 投后实绩录入 / 四维瀑布图 / 实绩转「我的真实参考店」
    // ------------------------------------------------------------------
    await page.getByRole("tab", { name: "保存与多方案对比" }).click();
    await page.getByLabel("版本标签（可编辑）").fill("P2 验收版本");
    await page.getByRole("checkbox", { name: /保存时即确认版本/ }).check();
    await page.getByRole("button", { name: "保存为新版本" }).click();
    const versionsTable = page.getByRole("table", { name: "已保存版本列表" });
    await expect(versionsTable.getByRole("row").filter({ hasText: "P2 验收版本" })).toBeVisible();

    await goView(page, "版本历史");
    await expect(page.getByRole("heading", { name: "投后实绩回填与预测复盘（P2-3）" })).toBeVisible();
    await page.getByRole("button", { name: /^录入月度实绩/ }).click();
    const monthInput = page.locator("#hist-actual-month");
    await monthInput.click();
    await monthInput.fill("202610");
    await expect(monthInput).toHaveValue("202610");
    await page.locator("#hist-actual-days").fill("30");
    await page.getByLabel("实际日客流（人/日）").fill("90");
    await page.getByLabel("实际客单价（元）").fill("14");
    await page.getByLabel("实际月营收（元）").fill("37800");
    await page.getByLabel("实际月总成本（元）").fill("43000");
    await page.getByLabel("实际月净利（元）").fill("-5200");
    await page.getByLabel(/实际固定成本（元，可选）/).fill("31000");
    await page.getByLabel(/备注（可选）/).fill("POS 导出");
    await page.getByRole("button", { name: "录入该月实绩" }).click();

    await expect(page.getByRole("heading", { name: "已录入实绩（按月份升序）" })).toBeVisible();
    const actualsTable = page.getByRole("table", { name: "已录入投后实绩" });
    await expect(actualsTable).toContainText("202610");
    await expect(page.getByRole("heading", { name: "预测 vs 实绩与四维利润偏差归因" })).toBeVisible();
    const attributionTable = page.getByRole("table", { name: "预测 vs 实绩四维利润偏差归因表" });
    await expect(attributionTable).toBeVisible();
    await expect(attributionTable).toContainText("偏差 / 说明");
    await expect(attributionTable).toContainText("客流与营业天数贡献");
    await expect(
      page.getByRole("img", { name: /投后实绩四维利润偏差归因瀑布图/ }),
    ).toBeVisible();
    await expect(page.getByText(/四维利润偏差归因/).first()).toBeVisible();

    // 实绩转「我的真实参考店」→ 携带到测算页并启用参考店校准
    await expect(page.getByRole("heading", { name: "实绩转「我的真实参考店」（reference_store 最高优先级）" })).toBeVisible();
    await page.getByRole("button", { name: "实绩转「我的真实参考店」", exact: true }).click();
    const refSaved = page.getByRole("status").filter({ hasText: "已写入「我的真实参考店」" });
    await expect(refSaved).toBeVisible();
    await expect(refSaved).toContainText("示例·建设路社区店（投后实绩参考店）");
    await page.getByRole("button", { name: "前往测算页校准" }).click();

    await expect(page.getByRole("heading", { name: "测算与方案对比", level: 2 })).toBeVisible();
    await expect(ribbonStatus).toContainText("已与最新参数同步");
    await expect(page.getByText("校准方式：参考店校准")).toBeVisible();
    await page.getByRole("button", { name: /参考店校准（可选，P0-1/ }).click();
    await expect(page.getByRole("checkbox", { name: /使用参考店校准/ })).toBeChecked();
    await expect(page.getByLabel("参考店日客流")).toHaveValue("90");
    await expect(profitKpi).not.toHaveText("—");

    await expectNoHorizontalOverflow(page, "P0/P1/P2 流程结束");
    guards.expectClean({ allowHttpStatus: [409, 422] });
  });
});
