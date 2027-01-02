import type { JSX } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import PillButton from "@/components/ui/PillButton";
import ComparisonPanel from "@/components/shared/ComparisonPanel";
import type { ComparisonResult } from "@/types/api";
import { formatVersionStatus } from "@/utils/format";
import { versionLabel, type VersionSummary } from "./historyLogic";
import "./history.css";

export interface CompareSectionProps {
  versions: VersionSummary[];
  selectedVersion: VersionSummary | null;
  compareIds: string[];
  onToggle: (versionId: string) => void;
  comparison: ComparisonResult | null;
  comparing: boolean;
  error: string | null;
  onCompare: () => void;
  onGoReport: () => void;
}

/** 底部跨版本对比区：勾选 2–3 个版本生成对比（复用 ComparisonPanel），并可携带选中版本前往 04 报告。 */
export default function CompareSection({
  versions,
  selectedVersion,
  compareIds,
  onToggle,
  comparison,
  comparing,
  error,
  onCompare,
  onGoReport,
}: CompareSectionProps): JSX.Element {
  return (
    <Card heading="跨版本对比（2–3 个版本）" hint="勾选 2–3 个版本生成并排对比">
      <p className="hist-compare-hint">
        选择 2–3 个版本进行对比（当前已选 {compareIds.length} 个）。
      </p>
      <div className="hist-compare-picker" role="group" aria-label="可选对比版本">
        {versions.map((version) => (
          <Chip
            key={version.version_id}
            active={compareIds.includes(version.version_id)}
            onClick={() => onToggle(version.version_id)}
          >
            v{version.version_no} · {versionLabel(version)}
          </Chip>
        ))}
      </div>
      <div className="hist-compare-actions">
        <PillButton onClick={onCompare} loading={comparing}>
          生成对比
        </PillButton>
        <PillButton variant="secondary" onClick={onGoReport} disabled={!selectedVersion}>
          携带选中版本前往「04 报告」
        </PillButton>
        {selectedVersion ? (
          <span className="hist-compare-hint">
            已选中：v{selectedVersion.version_no} · {versionLabel(selectedVersion)}（
            {formatVersionStatus(selectedVersion.status)}）
          </span>
        ) : null}
      </div>
      {error ? (
        <Banner tone="bad" title="对比失败">
          {error}
        </Banner>
      ) : null}
      {comparison ? (
        <div className="hist-compare-result">
          <ComparisonPanel
            comparison={comparison}
            title="版本对比结果"
            hint={`${comparison.columns?.length ?? 0} 个版本`}
          />
        </div>
      ) : null}
    </Card>
  );
}
