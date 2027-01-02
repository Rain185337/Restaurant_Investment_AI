/**
 * 位置数据快照展示区：
 * 强制透出数据性质徽标与「指数不是人数 / 月均非实时」口径，并用 4 个分段 Tabs
 * 组织客群画像 / 日型与小时客流 / 竞争供给与可达圈 / 数据来源，避免纵向信息墙。
 */
import { useState, type JSX, type ReactNode } from "react";
import Banner from "@/components/ui/Banner";
import Collapsible from "@/components/ui/Collapsible";
import DataTable, { type DataTableColumn } from "@/components/ui/DataTable";
import Tabs, { tabPanelId } from "@/components/ui/Tabs";
import Tag from "@/components/ui/Tag";
import SourceList from "@/components/shared/SourceList";
import {
  DailyTrafficChart,
  DistributionBarChart,
  HourlyTrafficChart,
  TgiChart,
} from "@/components/charts";
import type {
  DailyTrafficDatum,
  HourlyTrafficDatum,
  LocationDemographicsDisplay,
  LocationDisplay,
  SiteSnapshot,
} from "@/types/api";
import { INDEX_NOTE, LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";
import {
  formatDayType,
  formatIndex,
  formatNumber,
  formatReachMode,
  formatStoreType,
} from "@/utils/format";
import "./location.css";

export interface LocationSnapshotProps {
  snapshot: SiteSnapshot;
  display: LocationDisplay;
}

interface SummaryRow {
  label: string;
  value: string;
}

interface KeyValueRow {
  label: string;
  value: string;
}

const SNAPSHOT_TABS = [
  { key: "demographics", label: "客群画像" },
  { key: "traffic", label: "日型与小时客流" },
  { key: "competition", label: "竞争供给与可达圈" },
  { key: "sources", label: "数据来源" },
];

function SummaryTable({ rows, caption }: { rows: SummaryRow[]; caption: string }): JSX.Element {
  const columns: DataTableColumn<SummaryRow>[] = [
    { key: "label", header: "指标" },
    { key: "value", header: "取值" },
  ];
  return (
    <DataTable
      columns={columns}
      rows={rows}
      rowKey={(row) => row.label}
      caption={caption}
      emptyText="暂无数据"
    />
  );
}

function ChartCard({
  title,
  children,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  wide?: boolean;
}): JSX.Element {
  return (
    <div className={`loc-chart-card${wide ? " loc-chart-wide" : ""}`}>
      <h4 className="loc-chart-title">{title}</h4>
      {children}
    </div>
  );
}

function DemographicsPanel({
  demographics,
}: {
  demographics: LocationDemographicsDisplay;
}): JSX.Element {
  const age = demographics.age || [];
  const gender = demographics.gender || [];
  const consumption = demographics.consumption || [];
  const diningConsumption = demographics.dining_consumption || [];
  const diningPreference = demographics.dining_preference || [];
  const tgi = demographics.tgi || [];
  const visitAge = demographics.visit_age || [];
  const visitGender = demographics.visit_gender || [];
  const hasVisitorDiff =
    (visitAge.length > 0 && JSON.stringify(visitAge) !== JSON.stringify(age)) ||
    (visitGender.length > 0 && JSON.stringify(visitGender) !== JSON.stringify(gender));
  const tgiRows: KeyValueRow[] = tgi.map((item) => ({
    label: item.name,
    value: formatNumber(item.value, 2),
  }));

  return (
    <div className="loc-tab-body">
      <section aria-label="客群规模与统计口径">
        <h4 className="loc-section-title">客群规模与统计口径</h4>
        <SummaryTable rows={demographics.metrics || []} caption="客群规模与统计口径指标表" />
      </section>

      <section aria-label="客群画像分布">
        <h4 className="loc-section-title">客群画像（常驻客群分布与 TGI）</h4>
        <div className="loc-chart-grid">
          <ChartCard title="年龄分布（常驻客群）">
            <DistributionBarChart
              data={age}
              title="年龄分布（常驻客群）"
              emptyText="未返回年龄分布"
            />
          </ChartCard>
          <ChartCard title="性别分布（常驻客群）">
            <DistributionBarChart
              data={gender}
              title="性别分布（常驻客群）"
              emptyText="未返回性别分布"
            />
          </ChartCard>
          <ChartCard title="消费水平（常驻客群）">
            <DistributionBarChart
              data={consumption}
              title="消费水平（常驻客群）"
              emptyText="未返回消费水平分布"
            />
          </ChartCard>
          <ChartCard title="餐饮消费水平（常驻客群）">
            <DistributionBarChart
              data={diningConsumption}
              title="餐饮消费水平（常驻客群）"
              emptyText="未返回餐饮消费水平分布"
            />
          </ChartCard>
          <ChartCard title="餐饮偏好（品类占比）">
            <DistributionBarChart
              data={diningPreference}
              title="餐饮偏好（品类占比）"
              emptyText="未返回餐饮偏好分布"
            />
          </ChartCard>
          <ChartCard title="TGI 目标群体指数（1.0 = 城市基准，非百分比）">
            <TgiChart
              data={tgi}
              title="TGI 目标群体指数"
              emptyText="未返回 TGI（当前夹具/接口未开启该维度）"
            />
            {tgiRows.length ? (
              <div className="loc-subtable">
                <SummaryTable rows={tgiRows} caption="TGI 指标明细表" />
              </div>
            ) : null}
          </ChartCard>
        </div>
      </section>

      {hasVisitorDiff ? (
        <section aria-label="到访客群画像">
          <h4 className="loc-section-title">到访客群画像（visitor_profile）</h4>
          <div className="loc-chart-grid">
            {visitAge.length ? (
              <ChartCard title="年龄分布（到访客群）">
                <DistributionBarChart
                  data={visitAge}
                  title="年龄分布（到访客群）"
                  emptyText="未返回到访客群年龄分布"
                />
              </ChartCard>
            ) : null}
            {visitGender.length ? (
              <ChartCard title="性别分布（到访客群）">
                <DistributionBarChart
                  data={visitGender}
                  title="性别分布（到访客群）"
                  emptyText="未返回到访客群性别分布"
                />
              </ChartCard>
            ) : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}

function TrafficPanel({
  dailyTraffic,
  hourlyTraffic,
}: {
  dailyTraffic: DailyTrafficDatum[];
  hourlyTraffic: HourlyTrafficDatum[];
}): JSX.Element {
  const dailyRows: KeyValueRow[] = dailyTraffic.map((item) => ({
    label: item.label || formatDayType(item.day_type),
    value: item.value === null || item.value === undefined ? "—" : formatIndex(item.value),
  }));
  const hourlyRows: KeyValueRow[] = hourlyTraffic.map((item) => ({
    label: `${item.hour} 时`,
    value: formatIndex(item.value),
  }));

  return (
    <div className="loc-tab-body">
      <section aria-label="日型客流">
        <h4 className="loc-section-title">日型客流（月均天级指数）</h4>
        <div className="loc-chart-card loc-chart-wide">
          <DailyTrafficChart data={dailyTraffic} emptyText="快照未提供日型客流指数" />
        </div>
        <p className="loc-caption">指数仅代表相对热度，不是人数；月均天级数据非实时。</p>
        <SummaryTable rows={dailyRows} caption="日型客流指数表" />
      </section>

      <section aria-label="小时客流">
        <h4 className="loc-section-title">小时客流（月均小时级指数）</h4>
        <div className="loc-chart-card loc-chart-wide">
          <HourlyTrafficChart data={hourlyTraffic} emptyText="快照未提供小时客流指数" />
        </div>
        <p className="loc-caption">指数仅代表相对热度，不是人数；缺失小时不臆造（见快照数据提示）。</p>
        {hourlyRows.length ? (
          <Collapsible
            heading="小时明细表"
            hint="月均小时级指数（非人数）"
            badge={`${hourlyRows.length} 个时段`}
            defaultOpen={false}
            className="loc-subcollapsible"
          >
            <SummaryTable rows={hourlyRows} caption="小时客流指数表" />
          </Collapsible>
        ) : (
          <p className="loc-caption">快照未提供小时客流指数。</p>
        )}
      </section>
    </div>
  );
}

function CompetitionPanel({ display }: { display: LocationDisplay }): JSX.Element {
  const competition = display.competition;
  const reach = display.reach;
  const items = competition.items || [];
  const reachNote =
    (reach as unknown as { note?: string } | undefined)?.note ||
    "可达圈为覆盖面积估算（km²），非人数；不同出行方式分别展示。";

  interface ItemRow {
    name: string;
    brand: string;
    address: string;
    distance: string;
  }
  const itemRows: ItemRow[] = items.map((item) => ({
    name: item.name || "—",
    brand: item.brand || "—",
    address: item.address || "—",
    distance:
      item.distance_m === null || item.distance_m === undefined
        ? "—"
        : formatNumber(item.distance_m, 0),
  }));
  const itemColumns: DataTableColumn<ItemRow>[] = [
    { key: "name", header: "名称" },
    { key: "brand", header: "品牌" },
    { key: "address", header: "地址" },
    { key: "distance", header: "距离（米）", numeric: true },
  ];

  interface ReachRow {
    mode: string;
    label: string;
    coverage: string;
  }
  const reachRows: ReachRow[] = (reach?.rows || []).map((row) => ({
    mode: row.mode,
    label: row.label || formatReachMode(row.mode),
    coverage:
      (row.entries || []).map((entry) => `${entry.label}：${entry.value}`).join("、") || "—",
  }));

  return (
    <div className="loc-tab-body">
      <section aria-label="竞争供给">
        <h4 className="loc-section-title">竞争供给</h4>
        <SummaryTable rows={competition.rows || []} caption="竞争供给指标表" />
        <div className="loc-inline-banner">
          <Banner tone="info" role="note" title="竞争供给口径提示">
            {competition.note ||
              "点位数量可能包含同一商场分区，不等于独立门店数；竞争强弱仅作温和修正。"}
          </Banner>
        </div>
        {competition.items_truncated ? (
          <Banner tone="warn" title="点位明细已截断">
            点位明细已截断（底层最多返回 200 条）；聚合数量/密度仍可用。
          </Banner>
        ) : null}
        {itemRows.length ? (
          <DataTable
            columns={itemColumns}
            rows={itemRows}
            rowKey={(row, index) => `${row.name}-${index}`}
            caption="同类竞争点位明细表"
          />
        ) : (
          <p className="loc-caption">未返回点位明细（poiDetail 未开启或夹具未包含）。</p>
        )}
      </section>

      <section aria-label="可达圈覆盖">
        <h4 className="loc-section-title">可达圈覆盖</h4>
        <DataTable
          columns={[
            { key: "label", header: "出行方式" },
            { key: "coverage", header: "可达时段与覆盖面积" },
          ]}
          rows={reachRows}
          rowKey={(row) => row.mode || row.label}
          caption="步行 / 骑行 / 驾车可达圈覆盖表"
          emptyText="快照未提供可达圈数据"
        />
        <p className="loc-caption">{reachNote}</p>
      </section>
    </div>
  );
}

function SourcesPanel({ display, snapshot }: { display: LocationDisplay; snapshot: SiteSnapshot }): JSX.Element {
  const sources = display.sources?.length ? display.sources : snapshot.sources || [];
  return (
    <div className="loc-tab-body">
      <Collapsible
        heading="数据来源清单（标注 tool / month / mock）"
        hint="逐条追溯数据口径与调用工具"
        badge={`${sources.length} 条来源`}
        defaultOpen
        className="loc-sources-collapsible"
      >
        <SourceList
          sources={sources}
          title="数据来源"
          hint="来源类型 · 调用工具 tool · 统计月份 month · 数据性质"
          emptyText="快照未附带来源记录"
        />
      </Collapsible>
    </div>
  );
}

export default function LocationSnapshot({ snapshot, display }: LocationSnapshotProps): JSX.Element {
  const [tab, setTab] = useState("demographics");
  const isMock = snapshot.is_mock !== false;
  const badge = display.badge || (isMock ? MOCK_BADGE : LIVE_BADGE);
  const indexNote = display.index_note || INDEX_NOTE;
  const month = display.month || snapshot.month || "—";
  const warnings = snapshot.warnings || [];
  const demographics =
    display.demographics || ({} as LocationDemographicsDisplay);
  const siteName = snapshot.site.name || snapshot.site.id;

  return (
    <div className="loc-snapshot">
      <div className="loc-snapshot-top">
        <div className="loc-tags">
          <Tag tone={isMock ? "warn" : "ok"} dot>
            {badge}
          </Tag>
          <Tag tone="neutral">统计月份 {month}</Tag>
          <span className="loc-caption muted">
            点位：{siteName}（{formatStoreType(snapshot.site.type)}）
          </span>
        </div>
        <Banner tone={isMock ? "warn" : "ok"} role="note" title={`数据性质：${badge}`}>
          {isMock
            ? "当前为示例数据（mock，非实时）：不是真实 MCP 返回，仅用于离线演示与验证。"
            : "当前为实时 MCP 数据（按统计月份口径）。"}
        </Banner>
        <Banner tone="info" role="note" title="口径提示">
          {indexNote}
        </Banner>
      </div>

      <Collapsible
        heading="点位信息与数据提示"
        hint={`${display.site_summary?.length || 0} 项点位信息 · ${warnings.length} 条数据提示`}
        badge={warnings.length ? `${warnings.length} 条提示` : undefined}
        badgeTone={warnings.length ? "warn" : "neutral"}
        defaultOpen={false}
        className="loc-info-collapsible"
      >
        <SummaryTable rows={display.site_summary || []} caption="点位信息表" />
        {warnings.length ? (
          <ul className="loc-note-list" aria-label="快照数据提示">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        ) : null}
      </Collapsible>

      <div className="loc-tabs-row">
        <Tabs
          tabs={SNAPSHOT_TABS}
          value={tab}
          onChange={setTab}
          ariaLabel="位置快照分区"
          panelIdBase="loc-snapshot"
        />
      </div>
      <div
        className="loc-tabpanel"
        role="tabpanel"
        id={tabPanelId("loc-snapshot", tab)}
        aria-label={SNAPSHOT_TABS.find((item) => item.key === tab)?.label}
      >
        {tab === "demographics" ? <DemographicsPanel demographics={demographics} /> : null}
        {tab === "traffic" ? (
          <TrafficPanel
            dailyTraffic={display.daily_traffic || []}
            hourlyTraffic={display.hourly_traffic || []}
          />
        ) : null}
        {tab === "competition" ? <CompetitionPanel display={display} /> : null}
        {tab === "sources" ? <SourcesPanel display={display} snapshot={snapshot} /> : null}
      </div>
    </div>
  );
}
