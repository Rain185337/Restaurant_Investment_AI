import { useState, type JSX } from "react";
import Banner from "@/components/ui/Banner";
import Collapsible from "@/components/ui/Collapsible";
import PillButton from "@/components/ui/PillButton";
import type { CalcResult } from "@/types/api";
import { formatMoney, formatMonths } from "@/utils/format";
import { asNumber } from "./historyLogic";
import "./history.css";

export interface SaveVersionPanelProps {
  /** 当前工作区测算结果；为 null 时提示先去测算页 */
  calc: CalcResult | null;
  /** 新版本默认标签来源（当前点位名） */
  siteName: string;
  /** 保存新版本（成功即 resolve；失败 throw Error 供面板就地展示中文原因） */
  onSave: (label: string, confirmed: boolean) => Promise<void>;
  onGoCalc: () => void;
}

/**
 * 顶部可折叠抽屉：把当前测算保存为新版本（标签 + 保存时即确认开关）。
 * 默认收起，不抢版本时间轴与四维归因瀑布图的视觉主角位置。
 */
export default function SaveVersionPanel({
  calc,
  siteName,
  onSave,
  onGoCalc,
}: SaveVersionPanelProps): JSX.Element {
  const [label, setLabel] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSave = async () => {
    setError(null);
    setSaving(true);
    try {
      await onSave(label, confirmed);
      setLabel("");
      setConfirmed(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存新版本失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Collapsible
      heading="从当前测算保存为新版本"
      hint={calc ? "标签 + 保存时即确认" : "当前没有可保存的测算结果"}
      badge={calc ? undefined : "无测算"}
      badgeTone="warn"
    >
      <div className="hist-save-body">
        {calc ? (
          <>
            <p className="hist-save-summary num">
              当前测算：初始投入 {formatMoney(asNumber(calc.total_initial_investment))} ｜ 月净利{" "}
              {formatMoney(asNumber(calc.monthly_net_profit))} ｜ 静态回本{" "}
              {formatMonths(asNumber(calc.payback_months))}
            </p>
            <label className="field" htmlFor="hist-save-label">
              <span>新版本标签（可选）</span>
              <input
                id="hist-save-label"
                className="input"
                type="text"
                value={label}
                placeholder={`例如：${siteName || "社区店"}方案`}
                onChange={(event) => setLabel(event.target.value)}
              />
            </label>
            <label className="hist-check" htmlFor="hist-save-confirm">
              <input
                id="hist-save-confirm"
                type="checkbox"
                checked={confirmed}
                onChange={(event) => setConfirmed(event.target.checked)}
              />
              保存时即确认版本（confirmed）
            </label>
            {error ? (
              <Banner tone="bad" title="保存新版本失败">
                {error}
              </Banner>
            ) : null}
            <div className="hist-save-actions">
              <PillButton onClick={() => void handleSave()} loading={saving}>
                保存为新版本
              </PillButton>
              <span className="hist-save-note">
                {confirmed
                  ? "将直接保存为「已确认」版本（可继续应用）。"
                  : "未勾选时保存为「草稿」，草稿不可直接应用（会被后端 409 中文拒绝）。"}
              </span>
            </div>
            <p className="hist-save-note">
              写入内容包含：画像、参数、点位与快照、营收预估、测算结果、假设与确认审计（确认门禁不绕过）。
            </p>
          </>
        ) : (
          <>
            <Banner tone="warn" title="当前没有可保存的测算结果">
              请先在「03 测算与方案对比」完成测算，再回到此处保存新版本。
            </Banner>
            <div className="hist-save-actions">
              <PillButton variant="secondary" onClick={onGoCalc}>
                前往测算与方案对比
              </PillButton>
            </div>
          </>
        )}
      </div>
    </Collapsible>
  );
}
