/**
 * P1-3 实地踩点回填（可折叠抽屉）：
 * - 依据 meta.field_audit_rules 动态渲染物业硬件核查与 4 项微观曝光评分；
 * - 任何输入经 300ms 防抖调用 /location/field-audit/preview 实时预览（硬伤一票否决 🔴 红线拦截）；
 * - 保存写入 workspace.fieldAudit / params / snapshot 并清空依赖缓存；支持一键清空。
 * 所有硬伤判定与客流测算均由后端规则完成，前端不重写业务判定。
 */
import { useEffect, useMemo, useRef, useState, type JSX } from "react";
import { api } from "@/api/client";
import Banner from "@/components/ui/Banner";
import Collapsible from "@/components/ui/Collapsible";
import PillButton from "@/components/ui/PillButton";
import { useToast } from "@/components/ui/ToastProvider";
import { useDebounce } from "@/hooks";
import { useWorkspace } from "@/store/workspace";
import type {
  FieldAuditPreview,
  FieldAuditPreviewResponse,
  SiteSnapshot,
  SiteSpec,
} from "@/types/api";
import { formatPercent, formatRuleValue } from "@/utils/format";
import {
  applyAuditLocally,
  buildRawAuditPayload,
  formFromAudit,
  resolveModeOptions,
  resolveRelativeFactorOptions,
  resolveStatusOptions,
  stripFieldAudit,
  stripFieldAuditFromParams,
  type AuditFormState,
  type FieldAuditFormMeta,
  type FieldAuditRules,
} from "./helpers";
import "./location.css";

export interface FieldAuditFormProps {
  snapshot: SiteSnapshot;
  currentSite: SiteSpec | null;
  rules: FieldAuditRules;
  formMeta?: FieldAuditFormMeta | null;
  /** 保存/清空后把最新快照写回工作区（同时清空测算等依赖缓存） */
  onSnapshotUpdate: (snapshot: SiteSnapshot, preview: FieldAuditPreview | null) => void;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function buildPreviewBody(
  raw: Record<string, unknown>,
  snapshot: SiteSnapshot | null,
  profile: Record<string, unknown> | null,
  params: Record<string, unknown> | null,
  storeType: string | null,
): Record<string, unknown> {
  const body: Record<string, unknown> = { raw_audit: raw };
  if (snapshot) body.snapshot = snapshot;
  if (profile) body.profile = profile;
  if (params) body.params = params;
  if (storeType) body.store_type = storeType;
  return body;
}

function PreviewContent({ preview }: { preview: FieldAuditPreview }): JSX.Element {
  const property = preview.property || null;
  const micro = (preview.micro_exposure || null) as Record<string, unknown> | null;
  const dailyRange = preview.daily_range || null;
  const dailyMeta = (preview.daily_meta || null) as Record<string, unknown> | null;
  const warnings = preview.warnings || [];
  const violations = Array.isArray(property?.violations) ? property.violations : [];
  const keyRisks = Array.isArray(property?.key_risks) ? property.key_risks : [];
  const missingRequired: string[] = Array.isArray(property?.missing_required)
    ? (property!.missing_required as unknown[]).map((item) => String(item))
    : [];

  return (
    <>
      {property?.provided && property.blocked ? (
        <Banner tone="bad" role="alert" title="🔴 红线拦截预览：PROPERTY_COMPLIANCE_BLOCK">
          <div>
            不可整改物业硬伤（一票否决）：
            {violations
              .map((item) => item.label || item.key || item.message)
              .filter(Boolean)
              .join("、") || "必检项未通过"}
            。保存后重新测算将强制触发 🔴 红线拦截，不因租金低 / 营收高绕过。
          </div>
          {property.blocking_count ? (
            <div>不可整改硬伤数：{property.blocking_count}</div>
          ) : null}
        </Banner>
      ) : property?.provided ? (
        <Banner tone="ok" role="status" title="物业硬件核查预览：未发现不可整改硬伤">
          <div>
            {keyRisks.length
              ? `关键风险项：${keyRisks
                  .map((item) => item.label || item.key || item.message)
                  .filter(Boolean)
                  .join("、")}`
              : "必检项通过。"}
          </div>
          {missingRequired.length ? (
            <div>尚未核实必检项：{missingRequired.join("、")}</div>
          ) : null}
        </Banner>
      ) : null}

      <div className="loc-preview-rows">
        {micro && micro.provided ? (
          <div>
            微观曝光评分：得分 {formatRuleValue(micro.score)}（1~5）→ 系数{" "}
            {formatRuleValue(micro.factor)}（3.0 分 = 中性 1.00；范围 [0.75, 1.15]）
          </div>
        ) : null}
        {dailyRange ? (
          <div>
            实地客流校准（field_audit）：{formatRuleValue(dailyRange.low)} /{" "}
            {formatRuleValue(dailyRange.base)} / {formatRuleValue(dailyRange.high)} 人/日
            {dailyMeta?.mode ? `（${String(dailyMeta.mode)}）` : ""}
            。保存后重新测算生效；优先级：参考店 &gt; 实地踩点 &gt; 品类基准 &gt; peer &gt;
            district &gt; 未校准。
          </div>
        ) : null}
      </div>

      {warnings.length ? (
        <ul className="loc-note-list" aria-label="实地踩点预览提示">
          {warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

export default function FieldAuditForm({
  snapshot,
  currentSite,
  rules,
  formMeta,
  onSnapshotUpdate,
}: FieldAuditFormProps): JSX.Element {
  const { state, dispatch } = useWorkspace();
  const { toast } = useToast();
  const [form, setForm] = useState<AuditFormState>(() => formFromAudit(state.fieldAudit, rules));
  const [preview, setPreview] = useState<FieldAuditPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);

  const statusOptions = resolveStatusOptions(formMeta);
  const modeOptions = resolveModeOptions(formMeta);
  const relativeOptions = resolveRelativeFactorOptions(formMeta);
  const propertySpecs = Object.entries(rules.property_checks || {});
  const microWeights = rules.micro_exposure?.weights || {};
  const microItems = rules.micro_exposure?.items || {};
  const microEntries = Object.entries(microWeights);
  const rulesReady = propertySpecs.length > 0 || microEntries.length > 0;

  const payload = useMemo(() => buildRawAuditPayload(form), [form]);
  const payloadKey = useMemo(() => JSON.stringify(payload), [payload]);
  const debouncedKey = useDebounce(payloadKey, 300);

  const snapshotRef = useRef(snapshot);
  const profileRef = useRef(asRecord(state.profile));
  const paramsRef = useRef(asRecord(state.params));
  const currentSiteRef = useRef(currentSite);
  snapshotRef.current = snapshot;
  profileRef.current = asRecord(state.profile);
  paramsRef.current = asRecord(state.params);
  currentSiteRef.current = currentSite;

  // meta 异步到达时补齐规则键（避免首帧 rules 为空导致表单缺项）
  const ruleSignature = `${propertySpecs.map(([key]) => key).join(",")}|${microEntries
    .map(([key]) => key)
    .join(",")}`;
  useEffect(() => {
    setForm((prev) => {
      let changed = false;
      const property_checks = { ...prev.property_checks };
      for (const key of Object.keys(rules.property_checks || {})) {
        if (!(key in property_checks)) {
          property_checks[key] = "unknown";
          changed = true;
        }
      }
      const micro_exposure = { ...prev.micro_exposure };
      for (const key of Object.keys(rules.micro_exposure?.weights || {})) {
        if (!(key in micro_exposure)) {
          micro_exposure[key] = "";
          changed = true;
        }
      }
      return changed ? { ...prev, property_checks, micro_exposure } : prev;
    });
  }, [ruleSignature]);

  // 实时预览：输入防抖 300ms 后调用后端预览（空输入不发请求）
  useEffect(() => {
    if (debouncedKey === "{}") {
      setPreview(null);
      setPreviewError(null);
      setPreviewLoading(false);
      return undefined;
    }
    let cancelled = false;
    let raw: Record<string, unknown>;
    try {
      raw = JSON.parse(debouncedKey) as Record<string, unknown>;
    } catch {
      return undefined;
    }
    const body = buildPreviewBody(
      raw,
      snapshotRef.current,
      profileRef.current,
      paramsRef.current,
      currentSiteRef.current?.type || snapshotRef.current?.site?.type || null,
    );
    setPreviewLoading(true);
    setPreviewError(null);
    api
      .post<FieldAuditPreviewResponse>("/location/field-audit/preview", body)
      .then((res) => {
        if (cancelled) return;
        setPreview(res.preview ?? null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setPreviewError(err instanceof Error ? err.message : "实地踩点预览失败");
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [debouncedKey]);

  const clearAuditState = () => {
    onSnapshotUpdate(stripFieldAudit(snapshot), null);
    dispatch({ type: "SET_FIELD_AUDIT", fieldAudit: null });
    if (state.params) {
      dispatch({ type: "SET_PARAMS", params: stripFieldAuditFromParams(state.params) });
    }
    setForm(formFromAudit(null, rules));
    setPreview(null);
    setPreviewError(null);
    setAuditError(null);
  };

  const handleClear = () => {
    clearAuditState();
    toast("已清空实地踩点回填（快照与参数中的 field_audit 已移除）。", "default");
  };

  const handleSave = async () => {
    if (!rulesReady) return;
    if (payloadKey === "{}") {
      clearAuditState();
      toast("实地踩点回填为空（未填写物业/曝光/客流计数），已忽略。", "default");
      return;
    }
    setSaving(true);
    setAuditError(null);
    try {
      const body = buildPreviewBody(
        payload,
        snapshot,
        asRecord(state.profile),
        asRecord(state.params),
        currentSite?.type || snapshot.site.type || null,
      );
      const res = await api.post<FieldAuditPreviewResponse>(
        "/location/field-audit/preview",
        body,
      );
      const normalized = res.normalized_audit || {};
      const previewResult = res.preview ?? null;
      if (Object.keys(normalized).length === 0) {
        clearAuditState();
        toast("实地踩点回填为空（未填写物业/曝光/客流计数），已忽略。", "default");
        return;
      }
      dispatch({ type: "SET_FIELD_AUDIT", fieldAudit: normalized });
      if (res.params_with_audit) {
        dispatch({ type: "SET_PARAMS", params: res.params_with_audit });
      }
      const snapshotWithAudit =
        res.snapshot_with_audit || applyAuditLocally(snapshot, normalized);
      setPreview(previewResult);
      setPreviewError(null);
      onSnapshotUpdate(snapshotWithAudit, previewResult);
      const blocked = Boolean(previewResult?.property?.blocked);
      if (blocked) {
        toast(
          "已保存实地踩点回填：存在不可整改物业硬伤（一票否决），重新测算后将触发 🔴 红线拦截 PROPERTY_COMPLIANCE_BLOCK。",
          "bad",
        );
      } else {
        toast(
          "已保存实地踩点回填并写入当前快照，依赖缓存已清空（field_audit 校准优先级低于参考店、高于品类基准）。",
          "ok",
        );
      }
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "保存实地踩点回填失败";
      setAuditError(message);
      toast(`保存实地踩点回填失败：${message}`, "bad");
    } finally {
      setSaving(false);
    }
  };

  const blockedNow = Boolean(preview?.property?.blocked);
  const hasSavedAudit = Boolean(state.fieldAudit);
  const badgeText = blockedNow
    ? "🔴 硬伤拦截"
    : hasSavedAudit
      ? "已保存"
      : preview
        ? "已预览"
        : "未填写";
  const badgeTone = blockedNow ? "bad" : hasSavedAudit ? "ok" : preview ? "warn" : "neutral";

  return (
    <section className="card loc-audit-card">
      <Collapsible
        heading="实地踩点回填（P1-3 · 可选）"
        hint="物业红线 / 微观曝光 / 实测客流"
        badge={badgeText}
        badgeTone={badgeTone}
        defaultOpen={false}
        className="loc-audit-collapsible"
      >
        <div className="loc-audit-form">
          <p className="loc-caption">
            P1-3 线下踩点闭环：物业硬伤一票否决（不可整改 → 🔴 红线拦截，不因租金低 /
            营收高绕过）；微观曝光 4 项 1~5 分（3 分 = 中性 1.00）；实测客流可用过路漏斗或竞品小票法；转化率与权重来自
            config/field_audit_rules.yaml（示例假设）。
          </p>

          {!rulesReady ? (
            <Banner tone="warn" title="实地踩点规则尚未加载">
              未读取到 meta.field_audit_rules，请确认 /api/v1/meta 已成功返回后重试。
            </Banner>
          ) : null}

          {auditError ? (
            <Banner tone="bad" role="alert" title="保存实地踩点回填失败">
              {auditError}
            </Banner>
          ) : null}

          <div className="loc-audit-preview" aria-live="polite">
            {previewLoading ? (
              <p className="loc-caption">正在计算实地踩点预览…</p>
            ) : null}
            {previewError ? (
              <p className="loc-caption">实时预览暂不可用：{previewError}</p>
            ) : null}
            {preview ? <PreviewContent preview={preview} /> : null}
          </div>

          <h4 className="loc-subtitle">1) 物业硬件核查（不可整改硬伤一票否决）</h4>
          <div className="loc-audit-grid">
            {propertySpecs.map(([key, spec]) => (
              <label key={key} className="field loc-audit-field">
                <span>
                  {spec.label || key}
                  {spec.blocking ? "（必检）" : "（关键风险项）"}
                </span>
                <select
                  className="select"
                  value={form.property_checks[key] ?? "unknown"}
                  onChange={(event) =>
                    setForm((prev) => ({
                      ...prev,
                      property_checks: {
                        ...prev.property_checks,
                        [key]: event.target.value,
                      },
                    }))
                  }
                >
                  {statusOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                {spec.note ? <small className="loc-field-note">{spec.note}</small> : null}
              </label>
            ))}
          </div>

          <h4 className="loc-subtitle">2) 微观曝光与动线评分（1~5 分，0 = 未评分）</h4>
          <div className="loc-audit-grid">
            {microEntries.map(([key, weight]) => {
              const item = microItems[key] || {};
              const label = item.label || key;
              const weightText = formatPercent(Number(weight) || 0, 0);
              return (
                <label key={key} className="field loc-audit-field">
                  <span>
                    {label}（权重 {weightText}）
                  </span>
                  <select
                    className="select"
                    value={form.micro_exposure[key] ?? ""}
                    onChange={(event) =>
                      setForm((prev) => ({
                        ...prev,
                        micro_exposure: {
                          ...prev.micro_exposure,
                          [key]: event.target.value,
                        },
                      }))
                    }
                  >
                    <option value="">0（未评分）</option>
                    {[1, 2, 3, 4, 5].map((score) => (
                      <option key={score} value={String(score)}>
                        {score} 分
                      </option>
                    ))}
                  </select>
                  {item.hint ? <small className="loc-field-note">{item.hint}</small> : null}
                </label>
              );
            })}
          </div>
          <p className="loc-caption">
            提示：4 项都不填（0）时不启用曝光系数；只填部分维度会按已填维度重归一化权重。
          </p>

          <h4 className="loc-subtitle">3) 实测客流计数（可选，二选一；不填则仅做物业/曝光诊断）</h4>
          <div className="loc-audit-grid">
            <label className="field">
              <span>实地校准模式</span>
              <select
                className="select"
                value={form.mode}
                onChange={(event) => setForm((prev) => ({ ...prev, mode: event.target.value }))}
              >
                {modeOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>日均有效过路客流（人/日，过路客流漏斗法）</span>
              <input
                className="input"
                type="number"
                min={0}
                step={100}
                inputMode="decimal"
                value={form.daily_effective_footfall}
                onChange={(event) =>
                  setForm((prev) => ({
                    ...prev,
                    daily_effective_footfall: event.target.value,
                  }))
                }
              />
            </label>
            <label className="field">
              <span>同商圈竞品门店日单量（单/日，竞品小票对标法）</span>
              <input
                className="input"
                type="number"
                min={0}
                step={10}
                inputMode="decimal"
                value={form.competitor_daily_orders}
                onChange={(event) =>
                  setForm((prev) => ({
                    ...prev,
                    competitor_daily_orders: event.target.value,
                  }))
                }
              />
            </label>
            <label className="field">
              <span>竞品相对折算系数（避免新手照抄成熟老店峰值）</span>
              <select
                className="select"
                value={form.relative_factor}
                onChange={(event) =>
                  setForm((prev) => ({ ...prev, relative_factor: event.target.value }))
                }
              >
                {relativeOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="loc-caption">
            过路客流漏斗：日客流 = 日均有效过路客流 ×（昭示捕捉率 × 微观曝光系数）×
            进店转化率；竞品对标：日客流 = 竞品日单量 × 相对折算系数 × 微观曝光系数（区间
            ±10%）。
          </p>

          <div className="loc-actions">
            <PillButton
              onClick={() => void handleSave()}
              loading={saving}
              disabled={!rulesReady}
            >
              保存实地踩点回填并应用到当前快照
            </PillButton>
            <PillButton
              variant="secondary"
              onClick={handleClear}
              disabled={saving || !rulesReady}
            >
              清空实地踩点回填
            </PillButton>
          </div>
        </div>
      </Collapsible>
    </section>
  );
}
