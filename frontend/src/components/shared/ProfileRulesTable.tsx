import type { JSX, ReactNode } from "react";
import DataTable, { type DataTableColumn } from "@/components/ui/DataTable";
import Tag from "@/components/ui/Tag";
import {
  formatRuleValue,
  formatSeverity,
  formatSourceTag,
  severityTone,
} from "@/utils/format";
import type { AppliedRule } from "@/types/api";
import "./shared.css";

export interface ProfileRulesTableProps {
  rules: AppliedRule[];
  /** 成本参数/字段中文名映射（field → 中文标签）；缺省回退字段名 */
  fieldLabels?: Record<string, string>;
  title?: ReactNode;
  hint?: ReactNode;
  emptyText?: string;
  className?: string;
}

/**
 * 画像规则适配表：规则 / 名称 / 字段 / 调整前 / 调整后 / 原因 / 严重级 / 来源。
 * 只展示 ria.* 规则引擎产出的结果，不在前端重算任何数值。
 */
export default function ProfileRulesTable({
  rules,
  fieldLabels,
  title = "画像规则适配记录",
  hint,
  emptyText = "本次测算未触发画像规则适配",
  className = "",
}: ProfileRulesTableProps): JSX.Element {
  const columns: DataTableColumn<AppliedRule>[] = [
    {
      key: "rule",
      header: "规则",
      render: (rule) => <span className="num">{rule.rule || "—"}</span>,
    },
    {
      key: "label",
      header: "名称",
      render: (rule) => rule.label || rule.rule || "—",
    },
    {
      key: "field",
      header: "字段",
      render: (rule) => {
        if (!rule.field) return "—";
        return fieldLabels?.[rule.field] || rule.field;
      },
    },
    {
      key: "before",
      header: "调整前",
      numeric: true,
      render: (rule) => formatRuleValue(rule.before),
    },
    {
      key: "after",
      header: "调整后",
      numeric: true,
      render: (rule) => formatRuleValue(rule.after),
    },
    {
      key: "reason",
      header: "原因",
      render: (rule) => rule.reason || "—",
    },
    {
      key: "severity",
      header: "严重级",
      render: (rule) =>
        rule.severity ? (
          <Tag tone={severityTone(rule.severity)} dot>
            {formatSeverity(rule.severity)}
          </Tag>
        ) : (
          "—"
        ),
    },
    {
      key: "source",
      header: "来源",
      render: (rule) => <span className="muted">{formatSourceTag(rule.source)}</span>,
    },
  ];

  return (
    <section className={`profile-rules${className ? ` ${className}` : ""}`}>
      <div className="shared-section-head">
        <h3 className="shared-section-title">{title}</h3>
        {hint ? <span className="hint muted">{hint}</span> : null}
      </div>
      <DataTable
        columns={columns}
        rows={rules}
        rowKey={(rule, index) => `${rule.rule || "rule"}-${index}`}
        caption="画像规则适配记录"
        emptyText={emptyText}
      />
    </section>
  );
}
