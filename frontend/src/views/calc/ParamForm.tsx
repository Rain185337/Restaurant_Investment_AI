/**
 * 按 meta.cost_param_groups 分组的成本参数表单：
 * 仅「基础信息」默认展开，其余分组折叠；数值输入防抖重算由外层统一处理。
 */
import { useEffect, useId, useState, type JSX } from "react";
import Collapsible from "@/components/ui/Collapsible";
import Chip from "@/components/ui/Chip";
import type { CostParams, MetaResponse, ParamFieldMeta } from "@/types/api";

export interface ParamFormProps {
  meta: MetaResponse | null;
  params: CostParams;
  onChange: (patch: Partial<CostParams>) => void;
}

const FALLBACK_GROUPS: Record<string, string[]> = {
  基础信息: ["brand_name", "store_type", "store_area", "employees", "budget"],
  月度经营: ["monthly_rent", "daily_customers", "average_order_value", "material_cost_ratio"],
};

const FALLBACK_LABELS: Record<string, string> = {
  brand_name: "品牌名称",
  store_type: "店型",
  store_area: "面积",
  employees: "员工数",
  budget: "总预算",
  monthly_rent: "月租金",
  daily_customers: "日客流",
  average_order_value: "客单价",
  material_cost_ratio: "食材成本率",
};

function fieldMetaOf(meta: MetaResponse | null, field: string): ParamFieldMeta {
  const raw = meta?.param_field_meta?.[field];
  if (raw) return raw;
  return { label: FALLBACK_LABELS[field] || field, type: "number" };
}

interface NumberFieldProps {
  labelText: string;
  value: unknown;
  step?: number | null;
  min?: number | null;
  max?: number | null;
  onChange: (value: number) => void;
}

function NumberField({ labelText, value, step, min, max, onChange }: NumberFieldProps): JSX.Element {
  const numeric = typeof value === "number" && Number.isFinite(value) ? value : null;
  const [draft, setDraft] = useState(numeric === null ? "" : String(numeric));

  useEffect(() => {
    const parsed = draft === "" ? null : Number(draft);
    if (numeric === null) {
      if (draft !== "") setDraft("");
      return;
    }
    if (parsed === null || parsed !== numeric) setDraft(String(numeric));
    // 仅在外部数值变化时同步草稿，避免打断输入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [numeric]);

  return (
    <label className="field calc-field">
      <span>{labelText}</span>
      <input
        className="input num"
        type="number"
        inputMode="decimal"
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
  );
}

function ListField({
  labelText,
  value,
  onChange,
}: {
  labelText: string;
  value: unknown;
  onChange: (value: number[]) => void;
}): JSX.Element {
  const toText = (raw: unknown) =>
    Array.isArray(raw) ? raw.map((item) => String(item)).join(", ") : "";
  const [draft, setDraft] = useState(toText(value));
  const propText = toText(value);

  useEffect(() => {
    if (propText !== draft) setDraft(propText);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [propText]);

  return (
    <label className="field calc-field calc-field-wide">
      <span>{labelText}</span>
      <input
        className="input num"
        type="text"
        value={draft}
        placeholder="用英文逗号分隔，如 0.6, 0.8, 1"
        onChange={(event) => {
          const raw = event.target.value;
          setDraft(raw);
          const tokens = raw
            .split(/[,，]/)
            .map((item) => item.trim())
            .filter(Boolean);
          const numbers = tokens.map(Number);
          if (numbers.every((item) => Number.isFinite(item))) onChange(numbers);
        }}
      />
    </label>
  );
}

function FieldControl({
  field,
  meta,
  value,
  onChange,
}: {
  field: string;
  meta: MetaResponse | null;
  value: unknown;
  onChange: (value: unknown) => void;
}): JSX.Element {
  const info = fieldMetaOf(meta, field);
  const labelText = `${info.label}${info.unit ? `（${info.unit}）` : ""}`;
  const type = info.type || "number";

  if (field === "extras" || type === "object") {
    return (
      <div className="field calc-field calc-field-wide">
        <span>{labelText}</span>
        <p className="hint muted">由「P0 / P1 / P2 高级选项」与本表单自动维护（例如 defaults_used、渠道与合同配置）。</p>
      </div>
    );
  }

  if (field === "depreciable_asset_keys") {
    const selected = Array.isArray(value) ? value.map(String) : [];
    const options = info.options?.length
      ? info.options
      : (meta?.depreciable_key_labels
          ? Object.entries(meta.depreciable_key_labels).map(([optionValue, label]) => ({
              value: optionValue,
              label,
            }))
          : []);
    return (
      <div className="field calc-field calc-field-wide">
        <span>{labelText}</span>
        <div className="row" role="group" aria-label={labelText}>
          {options.map((option) => {
            const active = selected.includes(option.value);
            return (
              <Chip
                key={option.value}
                active={active}
                onClick={() => {
                  const next = active
                    ? selected.filter((item) => item !== option.value)
                    : [...selected, option.value];
                  onChange(next);
                }}
              >
                {option.label}
              </Chip>
            );
          })}
        </div>
      </div>
    );
  }

  if (type === "select") {
    const options = info.options?.length
      ? info.options
      : (meta?.store_type_options ?? []);
    return (
      <label className="field calc-field">
        <span>{labelText}</span>
        <select
          className="select"
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(event) => onChange(event.target.value)}
        >
          {!options.length ? <option value="">未指定</option> : null}
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>
    );
  }

  if (type === "text") {
    return (
      <label className="field calc-field">
        <span>{labelText}</span>
        <input
          className="input"
          type="text"
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      </label>
    );
  }

  if (type === "list") {
    return (
      <ListField
        labelText={labelText}
        value={value}
        onChange={(next) => onChange(next)}
      />
    );
  }

  return (
    <div className="calc-field-wrap">
      <NumberField
        labelText={labelText}
        value={value}
        step={type === "int" ? 1 : info.step}
        min={info.min}
        max={info.max}
        onChange={(next) => onChange(type === "int" ? Math.trunc(next) : next)}
      />
      {info.help ? <p className="calc-field-help muted">{info.help}</p> : null}
    </div>
  );
}

export default function ParamForm({ meta, params, onChange }: ParamFormProps): JSX.Element {
  const baseId = useId();
  const groups =
    meta?.cost_param_groups && Object.keys(meta.cost_param_groups).length
      ? meta.cost_param_groups
      : FALLBACK_GROUPS;

  return (
    <div className="stack calc-param-groups">
      {Object.entries(groups).map(([group, fields]) => {
        const list = Array.isArray(fields) ? fields : [];
        const defaultOpen = group === "基础信息";
        return (
          <Collapsible
            key={`${baseId}-${group}`}
            heading={group}
            hint={defaultOpen ? "默认展开" : undefined}
            badge={`${list.length} 项`}
            defaultOpen={defaultOpen}
          >
            <div className="calc-param-grid">
              {list.map((field) => (
                <FieldControl
                  key={field}
                  field={field}
                  meta={meta}
                  value={params[field]}
                  onChange={(value) => onChange({ [field]: value } as Partial<CostParams>)}
                />
              ))}
            </div>
          </Collapsible>
        );
      })}
    </div>
  );
}
