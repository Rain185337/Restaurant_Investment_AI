import type { JSX, ReactNode } from "react";
import "./ui.css";

export interface DataTableColumn<T> {
  /** 列标识（也用作单元格 key） */
  key: string;
  header: ReactNode;
  /** 数值列：右对齐 + 等宽数字（tabular-nums） */
  numeric?: boolean;
  /** 自定义单元格渲染；缺省读取 `(row as any)[key]` */
  render?: (row: T, index: number) => ReactNode;
  /** 表头/单元格额外类名 */
  className?: string;
}

export interface DataTableProps<T> {
  columns: DataTableColumn<T>[];
  rows: T[];
  rowKey?: (row: T, index: number) => string | number;
  /** 表格标题（读屏用） */
  caption?: string;
  /** 空数据文案，默认「暂无数据」 */
  emptyText?: string;
  className?: string;
  /** 高亮某一行（如实绩表新增行） */
  highlightKey?: string | number | null;
  onRowClick?: (row: T, index: number) => void;
}

function readCell<T>(row: T, key: string): ReactNode {
  const value = (row as Record<string, unknown>)[key];
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number" || typeof value === "string") return value;
  return String(value);
}

/**
 * 简洁数据表：外层横向可滚（`.table-wrap`），数值列右对齐等宽。
 */
export default function DataTable<T>({
  columns,
  rows,
  rowKey,
  caption,
  emptyText = "暂无数据",
  className = "",
  highlightKey,
  onRowClick,
}: DataTableProps<T>): JSX.Element {
  return (
    <div className="table-wrap ui-table-scroll">
      <table className={`data-table${className ? ` ${className}` : ""}`}>
        {caption ? <caption className="sr-only">{caption}</caption> : null}
        <thead>
          <tr>
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={[column.numeric ? "num" : "", column.className || ""]
                  .filter(Boolean)
                  .join(" ")}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td className="empty-cell" colSpan={columns.length || 1}>
                {emptyText}
              </td>
            </tr>
          ) : (
            rows.map((row, index) => {
              const key = rowKey ? rowKey(row, index) : index;
              const highlight =
                highlightKey !== null &&
                highlightKey !== undefined &&
                String(highlightKey) === String(key);
              return (
                <tr
                  key={key}
                  className={highlight ? "ui-row-highlight" : undefined}
                  onClick={onRowClick ? () => onRowClick(row, index) : undefined}
                >
                  {columns.map((column) => (
                    <td
                      key={column.key}
                      className={[column.numeric ? "num" : "", column.className || ""]
                        .filter(Boolean)
                        .join(" ")}
                    >
                      {column.render ? column.render(row, index) : readCell(row, column.key)}
                    </td>
                  ))}
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}
