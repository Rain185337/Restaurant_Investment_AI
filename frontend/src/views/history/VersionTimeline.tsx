import type { JSX } from "react";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import Tag from "@/components/ui/Tag";
import type { PlanSummary } from "@/types/api";
import {
  formatDateTime,
  formatVersionStatus,
  versionStatusTone,
} from "@/utils/format";
import { parentSourceLabel, versionLabel, versionMetricsText, type VersionSummary } from "./historyLogic";
import "./history.css";

export interface VersionTimelineProps {
  plans: PlanSummary[];
  /** 当前方案筛选（"all" 或 plan_id） */
  filterPlanId: string;
  onFilterChange: (planId: string) => void;
  /** 当前筛选下可见的版本 */
  versions: VersionSummary[];
  /** 全量版本（用于解析 parent_version_id 谱系标签） */
  allVersions: VersionSummary[];
  selectedVersionId: string | null;
  onSelect: (versionId: string) => void;
  loading: boolean;
}

/**
 * 方案筛选 + 版本谱系时间轴：每张卡片展示 v 序号、标签、状态徽章、
 * `parent_version_id` 回退来源与投入/净利/回本摘要。
 */
export default function VersionTimeline({
  plans,
  filterPlanId,
  onFilterChange,
  versions,
  allVersions,
  selectedVersionId,
  onSelect,
  loading,
}: VersionTimelineProps): JSX.Element {
  const planCounts = new Map<string, number>();
  for (const version of allVersions) {
    planCounts.set(version.plan_id, (planCounts.get(version.plan_id) || 0) + 1);
  }

  return (
    <Card
      heading="方案与版本谱系"
      hint={loading ? "读取方案库…" : `共 ${versions.length} 个版本`}
    >
      <div className="hist-plan-filter" role="group" aria-label="按方案筛选版本">
        <Chip active={filterPlanId === "all"} onClick={() => onFilterChange("all")}>
          全部方案
        </Chip>
        {plans.map((plan) => (
          <Chip
            key={plan.plan_id}
            active={filterPlanId === plan.plan_id}
            onClick={() => onFilterChange(plan.plan_id)}
          >
            {plan.name || plan.plan_id}（{planCounts.get(plan.plan_id) || 0}）
          </Chip>
        ))}
      </div>

      {versions.length === 0 ? (
        <p className="hist-empty-note">
          {loading
            ? "正在读取已保存版本…"
            : "该方案还没有已保存版本：请展开上方「从当前测算保存为新版本」保存第一个版本。"}
        </p>
      ) : (
        <ol className="hist-timeline" aria-label="版本演化时间轴">
          {versions.map((version) => {
            const selected = version.version_id === selectedVersionId;
            const status = version.status || "draft";
            return (
              <li key={version.version_id}>
                <button
                  type="button"
                  className={`hist-node${selected ? " is-selected" : ""}`}
                  aria-pressed={selected}
                  onClick={() => onSelect(version.version_id)}
                >
                  <span className="hist-node-dot" aria-hidden="true" />
                  <span className="hist-node-head">
                    <span className="hist-node-no">v{version.version_no}</span>
                    <span className="hist-node-name">{versionLabel(version)}</span>
                    <Tag tone={versionStatusTone(status)} dot>
                      {formatVersionStatus(status)}
                    </Tag>
                  </span>
                  {filterPlanId === "all" && version.plan_name ? (
                    <span className="hist-node-meta">所属方案：{version.plan_name}</span>
                  ) : null}
                  <span className="hist-node-meta">
                    创建时间：{formatDateTime(version.created_at)}
                  </span>
                  <span className="hist-node-parent">
                    {parentSourceLabel(version.parent_version_id, allVersions)}
                  </span>
                  <span className="hist-node-metrics">{versionMetricsText(version)}</span>
                  {version.defaults_badge ? (
                    <span className="hist-node-tags">
                      <Tag tone="warn">{version.defaults_badge}</Tag>
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}
