import { useId, useState, type FormEvent, type JSX } from "react";
import PillButton from "@/components/ui/PillButton";
import Tag from "@/components/ui/Tag";
import type { SlotView } from "@/types/api";
import { rawEditValue, slotStatusText, slotTagTone } from "./helpers";

export interface PendingAssumptionCardProps {
  slot: SlotView;
  onConfirm: (slot: SlotView) => Promise<void>;
  onEditConfirm: (slot: SlotView, raw: string) => Promise<void>;
  onReject: (slot: SlotView) => Promise<void>;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

/**
 * 待确认假设卡片（`ai_inferred_unconfirmed`）：琥珀色高亮 + 「确认 / 修改后确认 / 拒绝」。
 * 修改后确认的行内校验由后端判定，422 中文报错直接展示在卡片内（不吞错、不写入脏值）。
 */
export default function PendingAssumptionCard({
  slot,
  onConfirm,
  onEditConfirm,
  onReject,
}: PendingAssumptionCardProps): JSX.Element {
  const inputId = useId();
  const label = slot.label || slot.field_id;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(() => rawEditValue(slot));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (action: () => Promise<void>, fallback: string): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (err) {
      setError(errorMessage(err, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitEdit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const ok = await run(() => onEditConfirm(slot, draft), "修改后确认失败，请检查输入");
    if (ok) setEditing(false);
  };

  return (
    <div className="pending-card" role="group" aria-label={`待确认假设：${label}`}>
      <div className="pending-title">
        <b>{label}</b>
        <Tag tone={slotTagTone(slot.status)} dot>
          {slotStatusText(slot)}
        </Tag>
      </div>
      <div className="pending-value">{slot.display_value}</div>
      <div className="pending-meta">
        <span>来源：{slot.source_label || "未标注来源"}</span>
        {slot.note ? <span>说明：{slot.note}</span> : null}
        <span>未经确认不会进入方案、测算与报告。</span>
      </div>

      {editing ? (
        <form className="pending-edit" onSubmit={handleSubmitEdit}>
          <label className="sr-only" htmlFor={inputId}>
            修改「{label}」的值
          </label>
          <input
            id={inputId}
            className="pending-input"
            value={draft}
            autoComplete="off"
            aria-invalid={error ? true : undefined}
            onChange={(event) => setDraft(event.target.value)}
          />
          <div className="acts">
            <PillButton size="sm" type="submit" loading={busy}>
              确认修改
            </PillButton>
            <PillButton
              size="sm"
              variant="secondary"
              disabled={busy}
              onClick={() => {
                setEditing(false);
                setError(null);
                setDraft(rawEditValue(slot));
              }}
            >
              取消
            </PillButton>
          </div>
        </form>
      ) : (
        <div className="acts">
          <PillButton
            size="sm"
            loading={busy}
            aria-label={`确认「${label}」`}
            onClick={() => void run(() => onConfirm(slot), "确认失败，请稍后重试")}
          >
            确认
          </PillButton>
          <PillButton
            size="sm"
            variant="secondary"
            disabled={busy}
            aria-label={`修改后确认「${label}」`}
            onClick={() => {
              setDraft(rawEditValue(slot));
              setError(null);
              setEditing(true);
            }}
          >
            修改后确认
          </PillButton>
          <PillButton
            size="sm"
            variant="secondary"
            disabled={busy}
            aria-label={`拒绝「${label}」`}
            onClick={() => void run(() => onReject(slot), "拒绝失败，请稍后重试")}
          >
            拒绝
          </PillButton>
        </div>
      )}

      {error ? (
        <p className="pending-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
