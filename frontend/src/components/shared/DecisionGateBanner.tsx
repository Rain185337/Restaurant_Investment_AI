import type { JSX, ReactNode } from "react";
import Tag, { type TagTone } from "@/components/ui/Tag";
import { formatGateStatus, gateStatusTone } from "@/utils/format";
import type { DecisionGate, DecisionGateBucketItem } from "@/types/api";
import "./shared.css";

export interface DecisionGateBannerProps {
  gate: DecisionGate;
  /** 面板标题，默认「三层决策门禁」 */
  title?: ReactNode;
  /** 右侧附加信息 */
  hint?: ReactNode;
  className?: string;
}

interface TierSpec {
  key: "hard_kill" | "negotiable" | "verify_required";
  icon: string;
  title: string;
  description: string;
  tone: TagTone;
}

const TIERS: TierSpec[] = [
  {
    key: "hard_kill",
    icon: "🔴",
    title: "红线拦截",
    description: "不可通过整改消除的硬伤，不降条件即不建议推进",
    tone: "bad",
  },
  {
    key: "negotiable",
    icon: "🟡",
    title: "可谈判优化",
    description: "通过降租、压缩投入或调整经营动作可改善",
    tone: "warn",
  },
  {
    key: "verify_required",
    icon: "🔵",
    title: "前置核实",
    description: "签约前必须实地或书面核实的关键假设",
    tone: "info",
  },
];

function tierItems(gate: DecisionGate, key: TierSpec["key"]): DecisionGateBucketItem[] {
  const list = gate[key];
  return Array.isArray(list) ? list : [];
}

/**
 * 三层决策门禁（🔴 红线拦截 / 🟡 可谈判优化 / 🔵 前置核实）：
 * 顶部给出 ria.report 生成的总体结论与计数，下面按三层分层展示触发项。
 */
export default function DecisionGateBanner({
  gate,
  title = "三层决策门禁",
  hint,
  className = "",
}: DecisionGateBannerProps): JSX.Element {
  const status = gate?.gate_status || "";
  const tone = gateStatusTone(status);
  const tierOfStatus = TIERS.find((tier) =>
    (status === "red_blocked" && tier.key === "hard_kill") ||
    (status === "amber_negotiate" && tier.key === "negotiable") ||
    (status === "blue_verify_first" && tier.key === "verify_required"),
  );
  const statusLabel =
    (gate?.gate_label || "")
      .replace(/^[^\u4e00-\u9fa5A-Za-z0-9]+/u, "")
      .trim() ||
    tierOfStatus?.title ||
    formatGateStatus(status);
  const total =
    tierItems(gate, "hard_kill").length +
    tierItems(gate, "negotiable").length +
    tierItems(gate, "verify_required").length;
  const unmapped = Array.isArray(gate?.unmapped) ? gate.unmapped : [];

  return (
    <section className={`decision-gate tone-${tone}${className ? ` ${className}` : ""}`}>
      <div className="shared-section-head">
        <h3 className="shared-section-title">{title}</h3>
        {hint ? <span className="hint muted">{hint}</span> : null}
      </div>

      <div className={`decision-gate-summary gate-${tone}`} role="status">
        <Tag tone={tone} dot>
          {statusLabel}
        </Tag>
        <p className="decision-gate-summary-text muted">{gate.gate_text || "暂无门禁说明"}</p>
        <span className="decision-gate-count num">共 {total} 项</span>
      </div>

      <div className="decision-gate-tiers">
        {TIERS.map((tier) => {
          const items = tierItems(gate, tier.key);
          return (
            <div key={tier.key} className={`decision-tier tier-${tier.tone}`}>
              <div className="decision-tier-head">
                <span aria-hidden="true">{tier.icon}</span>
                <h4>{tier.title}</h4>
                <Tag tone={tier.tone}>{items.length} 项</Tag>
              </div>
              <p className="decision-tier-desc muted">{tier.description}</p>
              {items.length === 0 ? (
                <p className="decision-tier-empty muted">本层未触发</p>
              ) : (
                <ul className="decision-tier-list">
                  {items.map((item, index) => (
                    <li key={`${item.code || "item"}-${index}`}>
                      <span className="decision-tier-item-title">
                        {item.title || item.code || "未命名风险"}
                      </span>
                      <span className="decision-tier-item-code num muted">{item.code}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>

      {unmapped.length > 0 ? (
        <div className="decision-gate-unmapped">
          <p className="pending-note">以下风险项未归入三层（请人工判断）：</p>
          <ul>
            {unmapped.map((item, index) => (
              <li key={`${item.code || "unmapped"}-${index}`}>
                {item.title || item.code}
                <span className="num muted"> {item.code}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
