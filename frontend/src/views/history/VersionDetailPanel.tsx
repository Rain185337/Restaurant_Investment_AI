import type { JSX } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Collapsible from "@/components/ui/Collapsible";
import DataTable, { type DataTableColumn } from "@/components/ui/DataTable";
import PillButton from "@/components/ui/PillButton";
import Tag from "@/components/ui/Tag";
import SourceList from "@/components/shared/SourceList";
import type { VersionDetailResponse } from "@/types/api";
import {
  DASH,
  formatBadge,
  formatDateTime,
  formatMoney,
  formatMonth,
  formatNumber,
  formatStoreType,
  formatVersionStatus,
  versionStatusTone,
} from "@/utils/format";
import {
  asNumber,
  calcDetailRows,
  confirmActionLabel,
  defaultsBadgeText,
  defaultsUsedFlag,
  paramDetailRows,
  parentSourceLabel,
  revenueDetailRows,
  versionLabel,
  type KeyValueRow,
  type VersionSummary,
} from "./historyLogic";
import "./history.css";

export interface ApplyRejection {
  message: string;
  hint?: string;
}

export interface VersionDetailPanelProps {
  summary: VersionSummary | null;
  detail: VersionDetailResponse | null;
  loading: boolean;
  error: string | null;
  busy: "confirm" | "apply" | "rollback" | null;
  applyRejection: ApplyRejection | null;
  onConfirm: () => void;
  onApply: () => void;
  onRollback: () => void;
  paramFieldMeta: Record<string, { label?: string }> | null;
}

const KV_COLUMNS: DataTableColumn<KeyValueRow>[] = [
  { key: "label", header: "字段", className: "nowrap" },
  { key: "value", header: "值" },
];

function textOrDash(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value).trim();
  return text || DASH;
}

function profileRows(detail: VersionDetailResponse): KeyValueRow[] {
  const profile = detail.version.profile || {};
  const rows: KeyValueRow[] = [];
  const push = (key: string, label: string, value: string) => {
    if (value && value !== DASH) rows.push({ key, label, value });
  };
  push("city", "城市", textOrDash(profile.city));
  push("business_district", "商圈", textOrDash(profile.business_district));
  push("category", "品类", textOrDash(profile.category));
  push("brand", "品牌", textOrDash(profile.brand));
  if (profile.store_type) push("store_type", "店型", formatStoreType(profile.store_type));
  if (profile.area_sqm !== null && profile.area_sqm !== undefined) {
    push("area_sqm", "面积", `${formatNumber(asNumber(profile.area_sqm), 1)} ㎡`);
  }
  if (profile.budget !== null && profile.budget !== undefined) {
    push("budget", "预算", formatMoney(asNumber(profile.budget)));
  }
  if (profile.monthly_rent !== null && profile.monthly_rent !== undefined) {
    push("monthly_rent", "月租承受", formatMoney(asNumber(profile.monthly_rent)));
  }
  if (profile.average_salary !== null && profile.average_salary !== undefined) {
    push("average_salary", "人均月薪", formatMoney(asNumber(profile.average_salary)));
  }
  if (profile.franchise_fee !== null && profile.franchise_fee !== undefined) {
    push("franchise_fee", "加盟费", formatMoney(asNumber(profile.franchise_fee)));
  }
  push("experience", "行业经验", textOrDash(profile.experience));
  push("involvement", "参与方式", textOrDash(profile.involvement));
  push("risk_preference", "风险偏好", textOrDash(profile.risk_preference));
  if (profile.reference_store?.store_name) {
    push("reference_store", "参考店", profile.reference_store.store_name);
  }
  return rows;
}

function siteRows(detail: VersionDetailResponse): KeyValueRow[] {
  const version = detail.version;
  const site = version.site;
  if (!site) return [];
  const rows: KeyValueRow[] = [
    { key: "name", label: "点位名称", value: textOrDash(site.name) },
    { key: "type", label: "点位类型", value: textOrDash(site.type) },
    { key: "address", label: "地址", value: textOrDash(site.address) },
    { key: "city", label: "城市", value: textOrDash(site.city) },
    { key: "business_district", label: "商圈", value: textOrDash(site.business_district) },
    {
      key: "coordinate",
      label: "经纬度",
      value:
        site.longitude !== null && site.longitude !== undefined && site.latitude !== null && site.latitude !== undefined
          ? `${formatNumber(asNumber(site.longitude), 5)}, ${formatNumber(asNumber(site.latitude), 5)}`
          : DASH,
    },
    { key: "month", label: "统计月份", value: formatMonth(site.month) },
    { key: "data_kind", label: "数据性质", value: formatBadge(site.is_mock) },
  ];
  const snapshot = version.snapshot;
  if (snapshot) {
    rows.push(
      { key: "snap_month", label: "快照统计月份", value: formatMonth(snapshot.month) },
      { key: "snap_kind", label: "快照数据性质", value: formatBadge(snapshot.is_mock) },
      {
        key: "snap_sources",
        label: "快照来源条数",
        value: `${snapshot.sources?.length ?? 0} 条`,
      },
    );
    if (snapshot.warnings?.length) {
      rows.push({ key: "snap_warnings", label: "快照告警", value: snapshot.warnings.join("；") });
    }
  }
  if (version.candidate_sites?.length) {
    rows.push({
      key: "candidates",
      label: "候选点位",
      value: version.candidate_sites
        .map((siteItem) => siteItem.name || siteItem.id)
        .join("；"),
    });
  }
  return rows;
}

/**
 * 选中版本的操作与详情卡：确认 / 确认后应用（未确认草稿收到 409 时醒目展示中文拒绝）/
 * 回退生成新版本（历史保留），以及可折叠的版本完整详情。
 */
export default function VersionDetailPanel({
  summary,
  detail,
  loading,
  error,
  busy,
  applyRejection,
  onConfirm,
  onApply,
  onRollback,
  paramFieldMeta,
}: VersionDetailPanelProps): JSX.Element {
  if (error) {
    return (
      <Card heading="版本操作与详情">
        <Banner tone="bad" title="读取版本详情失败">
          {error}
        </Banner>
      </Card>
    );
  }

  if (!detail) {
    return (
      <Card heading="版本操作与详情" hint={loading ? "加载中…" : undefined}>
        <p className="hist-empty-note" role={loading ? "status" : undefined}>
          {loading
            ? "版本详情加载中…"
            : summary
              ? `版本 v${summary.version_no} · ${versionLabel(summary)} 的详情加载中，或暂未读取成功。`
              : "请在左侧版本时间轴中选择一个版本查看操作与完整详情。"}
        </p>
      </Card>
    );
  }

  const version = detail.version;
  const chain = detail.parent_chain || [];
  const chainText = chain.length
    ? `${chain.map((item) => `v${item.version_no}`).join(" → ")}（当前）`
    : "当前版本（无父版本）";
  const defaultsFlag = defaultsUsedFlag(version);

  const infoRows: KeyValueRow[] = [
    { key: "version_id", label: "版本编号", value: version.version_id },
    { key: "plan_id", label: "所属方案", value: version.plan_id },
    { key: "version_no", label: "版本号", value: `v${version.version_no}` },
    { key: "label", label: "标签", value: textOrDash(version.label) },
    { key: "status", label: "状态", value: formatVersionStatus(version.status) },
    { key: "created_at", label: "创建时间", value: formatDateTime(version.created_at) },
    { key: "applied_at", label: "应用时间", value: formatDateTime(version.applied_at) },
    {
      key: "parent",
      label: "父版本",
      value: parentSourceLabel(version.parent_version_id, detail.parent_chain || []),
    },
    { key: "notes", label: "备注", value: textOrDash(version.notes) },
    {
      key: "source",
      label: "保存来源",
      value: textOrDash((version.extra || {}).source),
    },
    { key: "defaults", label: "成本参数来源", value: defaultsBadgeText(version) },
  ];

  const profile = profileRows(detail);
  const site = siteRows(detail);
  const params = paramDetailRows(
    (version.params || null) as unknown as Record<string, unknown> | null,
    paramFieldMeta,
  );
  const calcRows = calcDetailRows(version.calc);
  const revenueRows = revenueDetailRows(version.revenue);
  const confirmations = version.confirmations || [];
  const unconfirmed = ((version.extra || {}).unconfirmed_fields || []) as string[];
  const assumptions = version.assumptions || [];

  return (
    <Card
      heading="版本操作与详情"
      hint="确认 → 应用 → 回退（回退生成新版本，历史保留）"
      actions={
        <Tag tone={versionStatusTone(version.status)} dot>
          {formatVersionStatus(version.status)}
        </Tag>
      }
    >
      <div className="stack">
        <div className="hist-detail-head">
          <span className="hist-node-no">v{version.version_no}</span>
          <span className="hist-node-name">{versionLabel(version)}</span>
        </div>

        <div className="hist-actions">
          <PillButton
            onClick={onConfirm}
            loading={busy === "confirm"}
            disabled={busy !== null || version.status === "applied"}
          >
            确认该版本
          </PillButton>
          <PillButton
            variant="secondary"
            onClick={onApply}
            loading={busy === "apply"}
            disabled={busy !== null}
          >
            确认后应用该版本
          </PillButton>
          <PillButton
            variant="secondary"
            onClick={onRollback}
            loading={busy === "rollback"}
            disabled={busy !== null}
          >
            回退到该版本（生成新版本）
          </PillButton>
        </div>

        {applyRejection ? (
          <Banner tone="bad" title="应用被拒绝：未确认版本不可应用" role="alert">
            <p>{applyRejection.message}</p>
            {applyRejection.hint ? <p>{applyRejection.hint}</p> : null}
            <p>
              请先点击「确认该版本」，确认后再执行应用；草稿版本不会绕过确认门禁。
            </p>
          </Banner>
        ) : null}

        <p className="hist-actions-note">
          「应用」仅接受已确认（confirmed）或已应用（applied）版本；未确认版本会被后端中文拒绝提示拦截。
          「回退」= 复制旧版本内容生成新版本（parent_version_id 指向来源），不删除、不改写历史。
        </p>

        <p className="hist-chain">父子链：{chainText}</p>

        <DataTable
          columns={KV_COLUMNS}
          rows={infoRows}
          rowKey={(row) => row.key}
          caption="版本基本信息"
        />

        {defaultsFlag === true ? (
          <Banner tone="warn" title="示例默认值">
            该版本的成本参数来自示例默认值（defaults_used=True），尚未按实际报价核对。
          </Banner>
        ) : null}

        <Collapsible heading="版本完整详情" hint="画像 / 点位快照 / 参数 / 测算 / 规则与确认记录">
          <div className="hist-detail-block">
            <h4 className="hist-sub">画像摘要</h4>
            {profile.length ? (
              <DataTable
                columns={KV_COLUMNS}
                rows={profile}
                rowKey={(row) => row.key}
                caption="版本画像摘要"
              />
            ) : (
              <p className="hist-empty-note">该版本未保存画像字段。</p>
            )}

            <h4 className="hist-sub">点位快照</h4>
            {site.length ? (
              <DataTable
                columns={KV_COLUMNS}
                rows={site}
                rowKey={(row) => row.key}
                caption="版本点位快照"
              />
            ) : (
              <p className="hist-empty-note">该版本未绑定点位与位置快照。</p>
            )}
            {version.snapshot?.sources?.length ? (
              <SourceList sources={version.snapshot.sources} title="快照数据来源" />
            ) : null}

            <h4 className="hist-sub">成本参数</h4>
            {params.length ? (
              <DataTable
                columns={KV_COLUMNS}
                rows={params}
                rowKey={(row) => row.key}
                caption="版本成本参数"
              />
            ) : (
              <p className="hist-empty-note">该版本未保存成本参数。</p>
            )}

            <h4 className="hist-sub">测算摘要</h4>
            {calcRows.length ? (
              <>
                <DataTable
                  columns={KV_COLUMNS}
                  rows={calcRows}
                  rowKey={(row) => row.key}
                  caption="版本测算摘要"
                />
                {version.calc?.warnings?.length ? (
                  <Banner tone="warn" title="测算告警">
                    {version.calc.warnings.join("；")}
                  </Banner>
                ) : null}
              </>
            ) : (
              <p className="hist-empty-note">该版本缺少测算结果（calc）。</p>
            )}
            {revenueRows.length ? (
              <DataTable
                columns={KV_COLUMNS}
                rows={revenueRows}
                rowKey={(row) => row.key}
                caption="版本营收预估"
              />
            ) : null}
            {version.revenue?.warnings?.length ? (
              <p className="hist-empty-note">营收告警：{version.revenue.warnings.join("；")}</p>
            ) : null}

            <h4 className="hist-sub">规则与确认记录</h4>
            {unconfirmed.length ? (
              <p className="hist-empty-note">
                待确认字段（保存时仍未确认）：{unconfirmed.join("、")}
              </p>
            ) : (
              <p className="hist-empty-note">保存时无遗留待确认字段。</p>
            )}
            {assumptions.length ? (
              <DataTable
                columns={[
                  { key: "text", header: "假设" },
                  {
                    key: "source",
                    header: "来源",
                    render: (row) =>
                      row.source?.label
                        ? `${row.source.label}${row.source.is_mock ? "（示例数据 mock）" : ""}`
                        : "模型假设",
                  },
                  {
                    key: "note",
                    header: "备注",
                    render: (row) => row.note || DASH,
                  },
                ]}
                rows={assumptions}
                rowKey={(row, index) => `${row.text}-${index}`}
                caption="版本假设清单"
              />
            ) : null}
            <DataTable
              columns={[
                {
                  key: "timestamp",
                  header: "时间",
                  className: "nowrap",
                  render: (row) => formatDateTime(row.timestamp),
                },
                {
                  key: "action",
                  header: "动作",
                  render: (row) => confirmActionLabel(row.action),
                },
                {
                  key: "field_id",
                  header: "字段",
                  render: (row) => row.field_id || "（版本状态）",
                },
                {
                  key: "old_value",
                  header: "旧值",
                  render: (row) =>
                    row.old_value === null || row.old_value === undefined
                      ? DASH
                      : String(row.old_value),
                },
                {
                  key: "new_value",
                  header: "新值",
                  render: (row) =>
                    row.new_value === null || row.new_value === undefined
                      ? DASH
                      : String(row.new_value),
                },
                { key: "actor", header: "操作人", render: (row) => row.actor || DASH },
                { key: "note", header: "备注", render: (row) => row.note || DASH },
              ]}
              rows={confirmations}
              rowKey={(row, index) => `${row.action || "c"}-${row.timestamp || index}`}
              caption="版本确认审计记录"
              emptyText="暂无确认审计记录（版本保存/确认/应用后会在此显示）"
            />
            {version.extra?.site_ranking ? (
              <p className="hist-empty-note">
                该版本保存时附带多点位批量筛选结果（site_ranking），可在「04 报告」中查看帕累托与排名详情。
              </p>
            ) : null}
            {version.notes ? (
              <p className="hist-empty-note">备注：{version.notes}</p>
            ) : null}
          </div>
        </Collapsible>
      </div>
    </Card>
  );
}
