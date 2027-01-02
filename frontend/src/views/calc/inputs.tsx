/** 测算视图共享的小型表单/表格基元（沿用 global.css 的 .field/.input/.data-table 视觉）。 */
import { useEffect, useState, type JSX, type ReactNode } from "react";
import DataTable from "@/components/ui/DataTable";

export interface SimpleTableProps {
  headers: ReactNode[];
  rows: ReactNode[][];
  caption: string;
  numericColumns?: number[];
  emptyText?: string;
}

/** 轻量表格：行以 ReactNode[] 给出，数值列右对齐 tabular-nums。 */
export function SimpleTable({
  headers,
  rows,
  caption,
  numericColumns = [],
  emptyText = "暂无数据",
}: SimpleTableProps): JSX.Element {
  const columns = headers.map((header, index) => ({
    key: `col-${index}`,
    header,
    numeric: numericColumns.includes(index),
  }));
  const tableRows = rows.map((cells, index) => ({ cells, __key: index }));
  return (
    <DataTable
      columns={columns.map((column, index) => ({
        ...column,
        render: (row: { cells: ReactNode[] }) => row.cells[index] ?? "—",
      }))}
      rows={tableRows}
      rowKey={(row) => row.__key}
      caption={caption}
      emptyText={emptyText}
    />
  );
}

export interface NumberInputProps {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  help?: string;
  wide?: boolean;
}

export function NumberInput({
  label,
  value,
  onChange,
  min,
  max,
  step,
  unit,
  help,
  wide,
}: NumberInputProps): JSX.Element {
  const numeric = Number.isFinite(value) ? value : 0;
  const [draft, setDraft] = useState(String(numeric));

  useEffect(() => {
    const parsed = draft === "" ? null : Number(draft);
    if (parsed === null || parsed !== numeric) setDraft(String(numeric));
    // 仅在外部数值变化时同步草稿，避免打断输入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [numeric]);

  return (
    <div className={`calc-field-wrap${wide ? " calc-field-wide" : ""}`}>
      <label className="field calc-field">
        <span>
          {label}
          {unit ? <em className="calc-field-unit">{unit}</em> : null}
        </span>
        <input
          className="input num"
          type="number"
          inputMode="decimal"
          aria-label={label}
          value={draft}
          step={step ?? undefined}
          min={min ?? undefined}
          max={max ?? undefined}
          onChange={(event) => {
            const raw = event.target.value;
            setDraft(raw);
            const parsed = raw === "" ? 0 : Number(raw);
            if (Number.isFinite(parsed)) onChange(parsed);
          }}
        />
      </label>
      {help ? <p className="calc-field-help muted">{help}</p> : null}
    </div>
  );
}

export interface CheckboxFieldProps {
  label: ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => void;
  help?: ReactNode;
  disabled?: boolean;
}

export function CheckboxField({
  label,
  checked,
  onChange,
  help,
  disabled,
}: CheckboxFieldProps): JSX.Element {
  return (
    <label className="calc-check">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span>
        <span className="calc-check-label">{label}</span>
        {help ? <span className="calc-check-help muted">{help}</span> : null}
      </span>
    </label>
  );
}

export interface TextInputProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  help?: string;
}

export function TextInput({ label, value, onChange, placeholder, help }: TextInputProps): JSX.Element {
  return (
    <div className="calc-field-wrap">
      <label className="field calc-field">
        <span>{label}</span>
        <input
          className="input"
          type="text"
          aria-label={label}
          value={value}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
      </label>
      {help ? <p className="calc-field-help muted">{help}</p> : null}
    </div>
  );
}

export interface SelectInputProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  help?: string;
}

export function SelectInput({ label, value, onChange, options, help }: SelectInputProps): JSX.Element {
  return (
    <div className="calc-field-wrap">
      <label className="field calc-field">
        <span>{label}</span>
        <select
          className="select"
          aria-label={label}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>
      {help ? <p className="calc-field-help muted">{help}</p> : null}
    </div>
  );
}
