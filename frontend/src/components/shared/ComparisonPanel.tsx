import { Fragment, type JSX, type ReactNode } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import { formatComparisonDelta, formatComparisonValue } from "@/utils/format";
import type { ComparisonColumn, ComparisonResult, ComparisonRow } from "@/types/api";
import "./shared.css";

export interface ComparisonPanelProps {
  comparison: ComparisonResult;
  /** 面板标题，默认「多方案对比」 */
  title?: ReactNode;
  /** 面板右上角附加信息（如来源标签） */
  hint?: ReactNode;
  className?: string;
}

function columnLabel(column: ComparisonColumn, index: number, baselineIndex: number): string {
  let name =
    column.label ||
    (column.version_no ? `v${column.version_no}` : column.version_id || column.id);
  if (column.plan_name) name = `${column.plan_name} · ${name}`;
  if (column.is_baseline || index === baselineIndex) name = `${name}（基准）`;
  return name;
}

/**
 * 多方案/多版本对比面板：并排表（RangeValue 渲染为区间）+ 较基准差值行 + 口径说明 + 差异小结 + 告警。
 */
export default function ComparisonPanel({
  comparison,
  title = "多方案对比",
  hint,
  className = "",
}: ComparisonPanelProps): JSX.Element {
  const { columns, rows, highlights, warnings } = comparison;
  const baselineIndex = Number.isInteger(comparison.baseline_index) ? comparison.baseline_index : 0;
  const baselineColumn = columns[baselineIndex];
  const baselineLabel =
    baselineColumn?.label ||
    (baselineColumn?.version_no ? `v${baselineColumn.version_no}` : "基准列");

  return (
    <Card
      heading={title}
      hint={hint}
      className={`comparison-panel${className ? ` ${className}` : ""}`}
      bodyPadding={false}
    >
      <div className="comparison-body">
        <p className="comparison-note muted">
          口径：以「{baselineLabel}」为基准列，「较基准差值」为各列相对基准列的绝对变化；区间按
          「低 ~ 高（中位 中）」展示，未标注单位时保留原始精度。
        </p>

        {highlights.length > 0 ? (
          <div className="comparison-highlights" aria-label="差异小结">
            <h4 className="comparison-subtitle">差异小结</h4>
            <ul>
              {highlights.map((item, index) => (
                <li key={`${item}-${index}`}>{item}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {warnings.length > 0 ? (
          <div className="comparison-warnings stack">
            {warnings.map((warning, index) => (
              <Banner key={`${warning}-${index}`} tone="warn">
                {warning}
              </Banner>
            ))}
          </div>
        ) : null}

        <div className="table-wrap ui-table-scroll">
          <table className="data-table comparison-table">
            <caption className="sr-only">多方案对比表（基准列：{baselineLabel}）</caption>
            <thead>
              <tr>
                <th scope="col">指标</th>
                {columns.map((column, index) => (
                  <th key={column.id || index} scope="col" className="num">
                    {columnLabel(column, index, baselineIndex)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td className="empty-cell" colSpan={columns.length + 1}>
                    暂无可对比指标
                  </td>
                </tr>
              ) : (
                rows.map((row: ComparisonRow) => {
                  const numeric = row.kind !== "list" && row.kind !== "text";
                  const label = row.unit ? `${row.label || row.key}（${row.unit}）` : row.label || row.key;
                  const deltas = row.delta_vs_baseline;
                  const showDelta = Boolean(deltas && deltas.length) && row.kind !== "list";
                  return (
                    <Fragment key={row.key}>
                      <tr className="comparison-row">
                        <th scope="row">{label}</th>
                        {columns.map((column, index) => (
                          <td
                            key={`${row.key}-${column.id || index}`}
                            className={numeric ? "num" : undefined}
                          >
                            {formatComparisonValue(
                              row,
                              row.values?.[index] ?? null,
                            )}
                          </td>
                        ))}
                      </tr>
                      {showDelta ? (
                        <tr className="comparison-delta-row">
                          <th scope="row">{(row.label || row.key) + "·较基准差值"}</th>
                          {columns.map((column, index) => {
                            const delta = deltas?.[index] ?? null;
                            const isBaseline = index === baselineIndex;
                            const text = formatComparisonDelta(row, delta, index, baselineIndex);
                            return (
                              <td
                                key={`${row.key}-delta-${column.id || index}`}
                                className={`num delta${isBaseline ? " baseline" : ""}`}
                              >
                                {text}
                              </td>
                            );
                          })}
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {comparison.generated_at ? (
          <p className="comparison-foot muted num">生成于 {comparison.generated_at}</p>
        ) : null}
      </div>
    </Card>
  );
}
