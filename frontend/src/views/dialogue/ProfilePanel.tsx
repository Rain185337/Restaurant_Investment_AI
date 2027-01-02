import type { JSX } from "react";
import Card from "@/components/ui/Card";
import Collapsible from "@/components/ui/Collapsible";
import PillButton from "@/components/ui/PillButton";
import ProgressRing from "@/components/ui/ProgressRing";
import Tag from "@/components/ui/Tag";
import type { SlotView } from "@/types/api";
import PendingAssumptionCard from "./PendingAssumptionCard";
import { isSlotConfirmed, slotHasValue, slotStatusText, slotTagTone } from "./helpers";

export interface ProfilePanelProps {
  slots: SlotView[];
  keyProgress: { confirmed: number; total: number };
  canGenerate: boolean;
  generating: boolean;
  /** 刚确认的字段：触发绿环微闪（1.1s） */
  flashFieldId?: string | null;
  onConfirm: (slot: SlotView) => Promise<void>;
  onEditConfirm: (slot: SlotView, raw: string) => Promise<void>;
  onReject: (slot: SlotView) => Promise<void>;
  onGenerate: () => void;
}

function SlotTag({ slot }: { slot: SlotView }): JSX.Element | null {
  if (!slotHasValue(slot)) return null;
  return (
    <Tag tone={slotTagTone(slot.status)} dot={slot.status === "ai_inferred_unconfirmed"}>
      {slot.status === "confirmed" ? `✓ ${slotStatusText(slot)}` : slotStatusText(slot)}
    </Tag>
  );
}

/**
 * 右侧需求画像卡：ProgressRing（10 项关键信息完成度）+ 待确认假设卡片
 * + 分组槽位卡片（已确认 / 用户填写 / AI 推断待确认 / 待补充 + 来源）+ 附加槽位折叠区 + 确认门禁条。
 */
export default function ProfilePanel({
  slots,
  keyProgress,
  canGenerate,
  generating,
  flashFieldId,
  onConfirm,
  onEditConfirm,
  onReject,
  onGenerate,
}: ProfilePanelProps): JSX.Element {
  const keySlots = slots.filter((slot) => slot.group === "key");
  const extraSlots = slots.filter((slot) => slot.group === "extra");
  const pendingSlots = slots.filter((slot) => slot.is_pending);

  const confirmedCount = keyProgress.confirmed;
  const totalCount = keyProgress.total || keySlots.length || 10;
  const missingKey = keySlots.filter((slot) => !isSlotConfirmed(slot));
  const gapCount = missingKey.length || Math.max(totalCount - confirmedCount, 0);
  const gapLabels = missingKey.map((slot) => slot.label || slot.field_id).join("、");
  const gateText = canGenerate
    ? "关键信息已齐全并确认，可以生成方案"
    : `还差 ${gapCount} 项：${gapLabels || "关键信息"}`;

  const extraFilled = extraSlots.filter(slotHasValue).length;
  const extraPending = extraSlots.filter((slot) => slot.is_pending).length;

  return (
    <Card
      className="profile profile-panel"
      heading="需求画像"
      hint="只有「已确认 / 你填写」的信息会进入测算"
      headingLevel="h2"
      bodyPadding={false}
      actions={
        <ProgressRing
          value={confirmedCount}
          total={totalCount}
          size={44}
          label="关键信息完成度"
        />
      }
    >
      {pendingSlots.length > 0 ? (
        <section className="pending-zone" aria-label="待确认假设卡片">
          <div className="pending-head">
            <h3>待确认假设（{pendingSlots.length} 项）</h3>
            <p>
              以下 {pendingSlots.length} 项为 AI 推断或默认建议：未经你确认，不会进入方案、测算与报告。
            </p>
          </div>
          <div className="pending-list">
            {pendingSlots.map((slot) => (
              <PendingAssumptionCard
                key={slot.field_id}
                slot={slot}
                onConfirm={onConfirm}
                onEditConfirm={onEditConfirm}
                onReject={onReject}
              />
            ))}
          </div>
        </section>
      ) : null}

      <div className="slots" aria-label="关键信息槽位">
        {keySlots.map((slot, index) => {
          const classes = [
            "slot",
            "pop",
            !slotHasValue(slot) ? "empty" : "",
            slot.is_pending ? "pending" : "",
            flashFieldId === slot.field_id ? "flash" : "",
          ]
            .filter(Boolean)
            .join(" ");
          return (
            <div
              key={slot.field_id}
              className={classes}
              data-field={slot.field_id}
              data-status={slot.status}
              style={{ animationDelay: `${Math.min(index, 8) * 60}ms` }}
            >
              <div className="l">
                <span>{slot.label || slot.field_id}</span>
                <SlotTag slot={slot} />
              </div>
              <div className="v">{slot.display_value || "待补充"}</div>
              {slotHasValue(slot) ? (
                <div className="slot-src">{slot.source_label || "未标注来源"}</div>
              ) : null}
            </div>
          );
        })}
      </div>

      {extraSlots.length > 0 ? (
        <div className="profile-extra">
          <Collapsible
            heading="附加信息（可选）"
            hint={`${extraFilled}/${extraSlots.length} 项已填写`}
            badge={extraPending > 0 ? `${extraPending} 项待确认` : undefined}
            badgeTone="warn"
            defaultOpen={extraFilled > 0}
          >
            <div className="extra-grid" aria-label="附加槽位">
              {extraSlots.map((slot) => (
                <div
                  key={slot.field_id}
                  className={`extra-row${slot.is_pending ? " pending" : ""}${
                    slotHasValue(slot) ? "" : " empty"
                  }`}
                >
                  <span className="l">{slot.label || slot.field_id}</span>
                  <span className="v">{slot.display_value || "待补充"}</span>
                  <SlotTag slot={slot} />
                </div>
              ))}
            </div>
          </Collapsible>
        </div>
      ) : null}

      <div className={`gate${canGenerate ? " ready" : ""}`} role="status" aria-live="polite">
        <p>{gateText}</p>
        <PillButton
          className={`generate-cta${canGenerate && !generating ? " pulse" : ""}`}
          onClick={onGenerate}
          disabled={!canGenerate}
          loading={generating}
        >
          {generating ? "测算中…" : "生成方案"}
        </PillButton>
      </div>
    </Card>
  );
}
