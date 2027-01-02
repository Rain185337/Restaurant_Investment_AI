/**
 * 01 对话开户视图的展示辅助：只做中文呈现与取值格式化，不含任何财务计算。
 * 枚举中文标签口径与 `ria/contracts.py` / `ria/agent/fields.py` 保持一致。
 */
import type { SlotView } from "@/types/api";
import { formatNumber, formatStoreType, type SemanticTone } from "@/utils/format";

/** `meta.demo_sentence` 未加载时的兜底示例原句（与 `ria.ui.flows.DEMO_SENTENCE` 逐字一致）。 */
export const DEMO_SENTENCE_FALLBACK =
  "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，第一次开店，我自己看店，不想冒太大风险";

/** 首屏换词药丸（2.6s 轮换，与原型一致）。 */
export const ROTATOR_WORDS = ["能不能开", "多久回本", "风险在哪"];

/** 首屏 5 步流程预览（与 TopNav 的 01–05 对应）。 */
export const FLOW_STEPS = ["对话开户", "点位数据", "测算对比", "报告", "版本历史"];

export interface ExamplePrompt {
  label: string;
  sentence: string;
}

/** 3 个示例原句芯片：首个用后端 `meta.demo_sentence`，其余为离线示例说法。 */
export function examplePrompts(demoSentence: string): ExamplePrompt[] {
  return [
    { label: "成都春熙路 · 40㎡ 奶茶", sentence: demoSentence },
    {
      label: "杭州滨江 · 60㎡ 面馆",
      sentence: "杭州滨江社区开一家 60㎡ 面馆，预算 45 万，开过店，兼职在店，风险适中",
    },
    {
      label: "深圳南山 · 80㎡ 轻食",
      sentence: "深圳南山商场里开 80㎡ 轻食店，预算 80 万，首次开店，托管经营，稳健",
    },
  ];
}

const ENUM_LABELS: Record<string, Record<string, string>> = {
  experience: { first_time: "首次开店", experienced: "有开店经验" },
  involvement: { full_time: "本人全职在店", part_time: "兼职在店", managed: "托管经营" },
  risk_preference: { conservative: "保守", balanced: "均衡", aggressive: "进取" },
};

/** 槽位/下一问的原始取值 → 中文展示（枚举走中文标签，数值走千分位）。 */
export function formatSuggestionValue(fieldId: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (fieldId === "store_type") return formatStoreType(String(value));
  const enumMap = ENUM_LABELS[fieldId];
  if (enumMap && typeof value === "string") return enumMap[value] || value;
  if (typeof value === "number") {
    return Number.isInteger(value) ? formatNumber(value, 0) : formatNumber(value, 2);
  }
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) return value.map(String).join("、");
  return String(value);
}

/** 槽位是否有取值（`missing` 视为无值）。 */
export function slotHasValue(slot: SlotView): boolean {
  return slot.value !== null && slot.value !== undefined && slot.status !== "missing";
}

/** 已确认 / 用户填写：只有这类槽位会进入方案、测算与报告。 */
export function isSlotConfirmed(slot: SlotView): boolean {
  return (
    (slot.status === "confirmed" || slot.status === "user_provided") &&
    slot.value !== null &&
    slot.value !== undefined
  );
}

/** 槽位状态标签语义色：已确认=ok / 用户填写=user / AI 推断待确认=warn。 */
export function slotTagTone(status: string): SemanticTone {
  if (status === "confirmed") return "ok";
  if (status === "ai_inferred_unconfirmed") return "warn";
  return "user";
}

/** 槽位状态标签文案：后端 `status_label` 优先，缺失时回落中文映射。 */
export function slotStatusText(slot: SlotView): string {
  if (slot.status_label) return slot.status_label;
  switch (slot.status) {
    case "confirmed":
      return "已确认";
    case "user_provided":
      return "用户已填写";
    case "ai_inferred_unconfirmed":
      return "AI 推断待确认";
    default:
      return "缺失";
  }
}

/**
 * 待确认卡片编辑框初始值：数值用原始数字，其余优先用中文展示值
 * （后端 `display.parse_slot_edit_value` 同时接受中文枚举与原始数字）。
 */
export function rawEditValue(slot: SlotView): string {
  const { value } = slot;
  if (value === null || value === undefined) return "";
  if (typeof value === "number" || typeof value === "boolean") {
    return typeof value === "boolean" ? (value ? "是" : "否") : String(value);
  }
  if (typeof value === "string") {
    const display = (slot.display_value || "").trim();
    return display && display !== "待补充" ? display : value;
  }
  if (Array.isArray(value)) return value.map(String).join("、");
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/** 抽取模式说明（与 `ria/ui/views_dialogue.py` 的中文口径一致）。 */
export function modeNoteText(modeText: string): string {
  return modeText.includes("LLM")
    ? "当前使用 LLM 适配器建议（仍为待确认，需逐项确认后才生效）。"
    : "当前仅使用规则抽取（离线，不访问网络）；配置 LLM 后将显示「LLM 增强模式」。";
}
