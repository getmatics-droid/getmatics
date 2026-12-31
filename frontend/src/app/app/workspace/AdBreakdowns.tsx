"use client";

/*
 * When and where the ads worked: by day of the week or hour, by device or Meta placement,
 * and by account. Loads its own figures for the page's dates, account, platform and campaign.
 */

import { useEffect, useState } from "react";
import { api, Change, Envelope, MetricRow, SummaryRow } from "@/lib/api";
import { titleCase, toNum } from "@/lib/format";
import { groupSums, MetricKey, metricOf, METRICS } from "@/lib/metrics";
import { colorMap, METRIC_COLOR, OTHER } from "@/lib/palette";
import { handleError } from "@/lib/session";
import { ErrorState } from "@/components/states";
import { Segmented } from "@/components/ui";
import { ChartCard, ColumnChart, Donut, HBars } from "@/components/viz";
import { Range } from "@/components/RangePicker";

type Rows = Envelope<MetricRow>;
interface Payload {
  summary: Envelope<SummaryRow>;
  devices: Rows;
  weekdays: Rows;
  hours: Rows;
  placements: Rows | null;
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const METRIC_CHOICES: MetricKey[] = ["conversions_value", "conversions", "cost", "clicks"];

export function AdBreakdowns({ workspaceId, range, account, setAccount, campaign, platform }: { workspaceId: string; range: Range; account: string; setAccount: (id: string) => void; campaign: string; platform: string }) {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [metric, setMetric] = useState<MetricKey>("conversions_value");
  const [timeView, setTimeView] = useState<"day" | "hour">("day");
  const [splitView, setSplitView] = useState<"device" | "placement">("device");

  useEffect(() => {
    let live = true;
    const [campAccount, campId] = campaign ? campaign.split("~") : ["", ""];
    const p = { start: range.start, end: range.end, account: campAccount || account || undefined, campaign_id: campId || undefined, platform: platform || undefined };
    const get = <E,>(path: string) => api.metrics<E>(workspaceId, path, p as never);
    Promise.all([
      get<Envelope<SummaryRow>>("summary"),
      get<Rows>("breakdown/device"),
      get<Rows>("breakdown/day_of_week"),
      get<Rows>("breakdown/hour"),
      // Meta placements (Facebook, Instagram, ...): empty without Meta accounts.
      platform === "google_ads" ? Promise.resolve(null) : get<Rows>("breakdown/platform").catch(() => null),
    ])
      .then(([summary, devices, weekdays, hours, placements]) => {
        if (!live) return;
        setData({ summary, devices, weekdays, hours, placements });
        setError(null);
      })
      .catch((err) => live && setError(handleError(err, "Could not load the figures by day and device.")));
    return () => {
      live = false;
    };
  }, [workspaceId, range.start, range.end, account, campaign, platform, retry]);

  if (error) return <ErrorState title="Could not load days and devices" message={error} onRetry={() => setRetry((n) => n + 1)} />;
  if (!data) return null;
  const currency = data.summary.currency ?? null;
  const accounts = data.summary.results;
  // Amounts in different currencies are never added together.
  const mixed = accounts.length > 1 && !currency;
  const key: MetricKey = mixed && (metric === "conversions_value" || metric === "cost") ? "conversions" : metric;
  const def = METRICS[key];

  const group = (e: Rows | null) => groupSums((e?.results ?? []) as Record<string, unknown>[], (r) => String(r.segment));
  const ranked = (e: Rows | null) => [...group(e).entries()].map(([seg, sums]) => ({ seg, sums })).sort((a, b) => (metricOf(b.sums, "cost") ?? 0) - (metricOf(a.sums, "cost") ?? 0));
  const times = group(timeView === "day" ? data.weekdays : data.hours);
  const timeLabels = timeView === "day" ? DAYS : Array.from({ length: 24 }, (_, h) => String(h));
  const timeValues = timeLabels.map((d) => (times.get(d) ? metricOf(times.get(d)!, key) : null));

  const devices = ranked(data.devices);
  const placements = ranked(data.placements);
  const placementNames = new Map((data.placements?.results ?? []).map((r) => [String(r.segment), String(r.placement ?? r.segment)]));
  const byPlacement = placements.length > 0 && splitView === "placement";
  const slices = byPlacement ? placements : devices;
  const name = (seg: string) => (byPlacement ? (placementNames.get(seg) ?? seg) : titleCase(seg));
  const colors = byPlacement ? colorMap(["facebook", "instagram", "messenger", "audience_network", "threads", "whatsapp"]) : colorMap(["MOBILE", "DESKTOP", "TABLET", "CONNECTED_TV", "OTHER"]);
  const total = slices.reduce((a, d) => a + (metricOf(d.sums, key) ?? 0), 0);
  if (!devices.length && !times.size) return null;

  return (
    <section className="stack" aria-labelledby="ad-breakdowns">
      <div className="section-head">
        <h2 id="ad-breakdowns">When and where</h2>
        <Segmented label="Figure" value={key} options={METRIC_CHOICES.filter((k) => !mixed || (k !== "cost" && k !== "conversions_value")).map((k) => ({ value: k, label: METRICS[k].label }))} onChange={setMetric} />
      </div>
      <div className="grid-12">
        <div className="span-6">
          <ChartCard
            title={`${def.label} by ${timeView === "day" ? "day of week" : "hour"}`}
            subtitle={timeView === "hour" ? "Account time zone" : undefined}
            extra={<Segmented label="Time" value={timeView} options={[{ value: "day", label: "Day" }, { value: "hour", label: "Hour" }]} onChange={setTimeView} />}
            csv={() => ({ headers: [timeView === "day" ? "Day" : "Hour", def.label], rows: timeLabels.map((l, i) => [l, timeValues[i]]) })}
          >
            {(big) => (
              <ColumnChart
                labels={timeLabels}
                values={timeValues}
                color={METRIC_COLOR[key]}
                format={(v) => def.fmt(v, currency)}
                labelFormat={timeView === "day" ? (d) => d.slice(0, 3) : (h) => (Number(h) % 6 === 0 ? h.padStart(2, "0") : "")}
                tooltipLabel={timeView === "day" ? (d) => d : (h) => `${h.padStart(2, "0")}:00 – ${h.padStart(2, "0")}:59`}
                share={timeView === "day"}
                height={big ? 420 : 190}
              />
            )}
          </ChartCard>
        </div>
        <div className="span-6">
          <ChartCard
            title={`${def.label} by ${byPlacement ? "Meta placement" : "device"}`}
            subtitle={byPlacement ? "Meta Ads accounts only" : undefined}
            extra={
              placements.length > 0 ? (
                <Segmented
                  label="Split"
                  value={splitView}
                  options={[
                    { value: "device", label: "Device" },
                    { value: "placement", label: "FB / IG" },
                  ]}
                  onChange={setSplitView}
                />
              ) : undefined
            }
            csv={() => ({
              headers: [byPlacement ? "Placement" : "Device", def.label, "Spend", "ROAS"],
              rows: slices.map((d) => [name(d.seg), metricOf(d.sums, key), metricOf(d.sums, "cost"), metricOf(d.sums, "roas")]),
            })}
          >
            {(big) =>
              slices.length ? (
                <Donut
                  items={slices.map((d) => ({ key: d.seg, label: name(d.seg), value: metricOf(d.sums, key) ?? 0, display: def.fmt(metricOf(d.sums, key), currency), color: colors.get(d.seg) ?? OTHER }))}
                  center={def.short(total, currency)}
                  centerLabel={def.label}
                  size={big ? 280 : 150}
                />
              ) : (
                <p className="small muted">No device data for this period yet.</p>
              )
            }
          </ChartCard>
        </div>
      </div>
      {accounts.length > 1 && !campaign && !mixed && (
        <section className="card">
          <div className="card-head">
            <h2>Accounts</h2>
            <span className="xsmall muted">Spend</span>
          </div>
          <div className="card-body">
            <HBars
              color={METRIC_COLOR.cost}
              onPick={setAccount}
              items={accounts.map((r) => {
                const spend = (r.cost as Change | undefined)?.current;
                return { key: r.account, label: r.account_name ?? r.account, value: toNum(spend), display: METRICS.cost.fmt(spend, r.currency), title: "Show only this account" };
              })}
            />
          </div>
        </section>
      )}
    </section>
  );
}
