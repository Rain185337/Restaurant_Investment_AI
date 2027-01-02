import { describe, expect, it } from "vitest";
import {
  formatBadge,
  formatBoolean,
  formatCalibration,
  formatComparisonDelta,
  formatComparisonValue,
  formatDateTime,
  formatGateStatus,
  formatIndex,
  formatMoney,
  formatMonth,
  formatMonthLabel,
  formatMonths,
  formatNumber,
  formatPeople,
  formatPercent,
  formatProviderMode,
  formatRange,
  formatRangeSpan,
  formatRuleValue,
  formatSeverity,
  formatSlotStatus,
  formatSourceKind,
  formatSourceLabel,
  formatSourceTag,
  formatStoreType,
  formatVersionStatus,
  gateStatusTone,
  rangeKind,
  slotStatusTone,
  sourceKindTone,
  versionStatusTone,
} from "@/utils/format";
import type { ComparisonRow, RangeValue, SourceRef } from "@/types/api";

const moneyRange: RangeValue = { low: 18132, base: 40097, high: 86244, unit: "元/月" };
const peopleRange: RangeValue = { low: 63, base: 96, high: 150, unit: "人/日" };
const ratioRange: RangeValue = { low: 0.05, base: 0.1, high: 0.2, unit: "%" };

describe("format.ts 数值口径", () => {
  it("金额：¥ 千分位 + 负数前导负号 + 空值占位", () => {
    expect(formatMoney(305000)).toBe("¥305,000");
    expect(formatMoney(3865.4, { digits: 1 })).toBe("¥3,865.4");
    expect(formatMoney(-10851)).toBe("-¥10,851");
    expect(formatMoney(1234, { symbol: false })).toBe("1,234");
    expect(formatMoney(null)).toBe("—");
    expect(formatMoney(undefined)).toBe("—");
    expect(formatMoney(Number.NaN)).toBe("—");
  });

  it("普通数值与人客、月数", () => {
    expect(formatNumber(1234.5, 1)).toBe("1,234.5");
    expect(formatPeople(86)).toBe("86 人/日");
    expect(formatPeople(95.5, 1)).toBe("95.5 人/日");
    expect(formatMonths(55.5)).toBe("55.5 个月");
    expect(formatMonths(null)).toBe("不可回本");
  });

  it("比率 → 百分比（0~1 口径）与指数", () => {
    expect(formatPercent(0.096)).toBe("9.6%");
    expect(formatPercent(0.0964, 2)).toBe("9.64%");
    expect(formatPercent(null)).toBe("—");
    expect(formatIndex(96.4)).toBe("96.4");
    expect(formatIndex(null)).toBe("—");
  });

  it("区间口径：低 ~ 高（中位 中）与跨度文本", () => {
    expect(rangeKind(moneyRange)).toBe("money");
    expect(rangeKind(peopleRange)).toBe("people");
    expect(rangeKind(ratioRange)).toBe("ratio");
    expect(rangeKind(null)).toBe("number");
    expect(formatRange(moneyRange)).toBe("¥18,132 ~ ¥86,244（中位 ¥40,097）");
    expect(formatRange(peopleRange)).toBe("63 人/日 ~ 150 人/日（中位 96 人/日）");
    expect(formatRange(ratioRange)).toBe("5.0% ~ 20.0%（中位 10.0%）");
    expect(formatRangeSpan(moneyRange)).toBe("¥18,132 – ¥86,244");
    expect(formatRange(null)).toBe("—");
  });

  it("月份与时间", () => {
    expect(formatMonth("202609")).toBe("2026-09");
    expect(formatMonth("")).toBe("—");
    expect(formatMonthLabel("202609")).toBe("2026 年 09 月");
    expect(formatDateTime("")).toBe("—");
    expect(formatDateTime("2026-01-02T03:04:00Z")).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });
});

describe("format.ts 来源与状态中文映射", () => {
  const mcpSource: SourceRef = {
    kind: "mcp",
    label: "春熙路客流",
    tool: "amap.traffic",
    month: "202609",
    is_mock: false,
  };
  const mockSource: SourceRef = { kind: "public", label: "公开资料", is_mock: true, month: "202608" };

  it("来源类型 / 标签 / 完整标签", () => {
    expect(formatSourceKind("user")).toBe("用户输入");
    expect(formatSourceKind("mcp")).toBe("位置数据（MCP）");
    expect(formatSourceKind(null)).toBe("模型假设");
    expect(formatSourceLabel(mcpSource)).toBe("位置数据（MCP）：春熙路客流［月份 202609］");
    expect(formatSourceLabel(mockSource)).toBe("公开资料［示例数据（mock，非实时）；月份 202608］");
    expect(formatSourceLabel(null)).toBe("未标注来源");
    expect(formatSourceTag(mcpSource)).toBe("位置数据（MCP）");
    expect(formatSourceTag(mockSource)).toBe("公开资料·示例数据（mock）");
    expect(sourceKindTone("mcp")).toBe("ok");
    expect(sourceKindTone("user")).toBe("user");
    expect(sourceKindTone("assumption")).toBe("warn");
  });

  it("槽位状态、严重级、版本状态、门禁、店型、校准方式", () => {
    expect(formatSlotStatus("ai_inferred_unconfirmed")).toBe("AI 推断待确认");
    expect(formatSlotStatus("missing")).toBe("缺失");
    expect(slotStatusTone("confirmed")).toBe("ok");
    expect(slotStatusTone("ai_inferred_unconfirmed")).toBe("warn");

    expect(formatSeverity("high")).toBe("高");
    expect(formatSeverity("medium")).toBe("中");
    expect(formatSeverity("info")).toBe("信息");
    expect(formatSeverity(null)).toBe("—");

    expect(formatVersionStatus("draft")).toBe("草稿");
    expect(formatVersionStatus("applied")).toBe("已应用");
    expect(versionStatusTone("draft")).toBe("warn");
    expect(versionStatusTone("confirmed")).toBe("ok");

    expect(formatCalibration("reference_store")).toBe("参考店校准");
    expect(formatCalibration("peer_relative")).toContain("peer_relative");
    expect(formatCalibration(null)).toBe("未知校准方式");

    expect(formatGateStatus("red_blocked")).toBe("🔴 红线拦截");
    expect(formatGateStatus("amber_negotiate")).toBe("🟡 可谈判优化");
    expect(formatGateStatus("blue_verify_first")).toBe("🔵 前置核实");
    expect(gateStatusTone("red_blocked")).toBe("bad");
    expect(gateStatusTone("amber_negotiate")).toBe("warn");
    expect(gateStatusTone("blue_verify_first")).toBe("info");
    expect(gateStatusTone("green_conditional")).toBe("ok");

    expect(formatStoreType("mall")).toBe("商场店");
    expect(formatStoreType("")).toBe("未指定");

    expect(formatProviderMode("mock")).toBe("示例数据 · 离线");
    expect(formatProviderMode("mcp")).toBe("实时 MCP");
    expect(formatBadge(true)).toBe("示例数据（mock，非实时）");
    expect(formatBadge(false)).toBe("实时 MCP 数据");
    expect(formatBoolean(true)).toBe("是");
    expect(formatBoolean(null)).toBe("—");
  });

  it("规则值与对比表单元格/差值", () => {
    expect(formatRuleValue(null)).toBe("—");
    expect(formatRuleValue(true)).toBe("是");
    expect(formatRuleValue(1.5)).toBe("1.5");
    expect(formatRuleValue(2)).toBe("2");
    expect(formatRuleValue("商场店")).toBe("商场店");

    const moneyRow: ComparisonRow = {
      key: "monthly_net_profit",
      label: "月净利",
      values: [3865, 10200],
      unit: "元/月",
      delta_vs_baseline: [0, 6335],
      kind: "number",
    };
    expect(formatComparisonValue(moneyRow, 3865)).toBe("¥3,865");
    expect(formatComparisonValue(moneyRow, moneyRange)).toBe("¥18,132 ~ ¥86,244（中位 ¥40,097）");
    expect(formatComparisonValue(moneyRow, null)).toBe("—");
    expect(formatComparisonValue({ key: "payback_months", values: [] }, null)).toBe("不可回本 / 无数据");
    expect(formatComparisonValue(moneyRow, ["A", "B"])).toBe("A；B");
    expect(formatComparisonDelta(moneyRow, 0, 0)).toBe("基准");
    expect(formatComparisonDelta(moneyRow, 6335, 1)).toBe("+¥6,335");
    expect(formatComparisonDelta(moneyRow, -1200, 1)).toBe("-¥1,200");
    expect(
      formatComparisonDelta({ key: "payback_months", unit: "月", values: [] }, 12.5, 1),
    ).toBe("+12.5 个月");
    expect(formatComparisonDelta({ key: "daily", unit: "人/日", values: [] }, 0, 2, 2)).toBe("基准");
    expect(formatComparisonDelta({ key: "daily", unit: "人/日", values: [] }, -6, 1)).toBe("-6.0 人/日");
    expect(formatComparisonDelta(moneyRow, null, 1)).toBe("—");
  });
});
