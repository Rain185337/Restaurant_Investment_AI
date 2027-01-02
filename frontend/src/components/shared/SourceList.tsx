import type { JSX, ReactNode } from "react";
import DataTable, { type DataTableColumn } from "@/components/ui/DataTable";
import Tag from "@/components/ui/Tag";
import {
  formatMonth,
  formatSourceKind,
  formatSourceLabel,
  sourceKindTone,
} from "@/utils/format";
import { LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";
import type { SourceRef } from "@/types/api";
import "./shared.css";

export interface SourceListProps {
  sources: SourceRef[];
  title?: ReactNode;
  hint?: ReactNode;
  emptyText?: string;
  className?: string;
}

type SourceRow = SourceRef & { __index: number };

/**
 * 数据来源表：突出来源类型、调用工具（tool）、统计月份（month）与 mock/实时 标注，
 * 便于评审与报告附录逐条追溯口径。
 */
export default function SourceList({
  sources,
  title = "数据来源",
  hint,
  emptyText = "暂无来源记录",
  className = "",
}: SourceListProps): JSX.Element {
  const rows: SourceRow[] = (sources || []).map((source, index) => ({
    ...source,
    __index: index,
  }));

  const columns: DataTableColumn<SourceRow>[] = [
    {
      key: "kind",
      header: "来源类型",
      render: (source) => (
        <Tag tone={sourceKindTone(source.kind)}>{formatSourceKind(source.kind)}</Tag>
      ),
    },
    {
      key: "label",
      header: "来源名称",
      render: (source) => formatSourceLabel(source),
    },
    {
      key: "tool",
      header: "调用工具",
      render: (source) =>
        source.tool ? <span className="num nowrap">{source.tool}</span> : "—",
    },
    {
      key: "month",
      header: "统计月份",
      render: (source) =>
        source.month ? (
          <span className="num nowrap">{formatMonth(source.month)}</span>
        ) : (
          "—"
        ),
    },
    {
      key: "mock",
      header: "数据性质",
      render: (source) =>
        source.is_mock ? (
          <Tag tone="warn">{MOCK_BADGE}</Tag>
        ) : (
          <Tag tone="ok">{LIVE_BADGE}</Tag>
        ),
    },
    {
      key: "note",
      header: "备注",
      render: (source) => {
        const parts: string[] = [];
        if (source.note) parts.push(source.note);
        if (source.retrieved_at) parts.push(`抓取于 ${source.retrieved_at}`);
        if (source.url) parts.push(source.url);
        return parts.length ? (
          <span className="source-note muted">{parts.join(" · ")}</span>
        ) : (
          "—"
        );
      },
    },
  ];

  return (
    <section className={`source-list${className ? ` ${className}` : ""}`}>
      <div className="shared-section-head">
        <h3 className="shared-section-title">{title}</h3>
        {hint ? <span className="hint muted">{hint}</span> : null}
      </div>
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(source) => source.__index}
        caption="数据来源清单"
        emptyText={emptyText}
      />
    </section>
  );
}
