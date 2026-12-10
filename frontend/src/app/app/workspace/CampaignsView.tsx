"use client";

import { ReactNode, useEffect, useRef, useState } from "react";
import { api, Envelope, MetricRow } from "@/lib/api";
import { titleCase } from "@/lib/format";
import { MetricKey, METRICS } from "@/lib/metrics";
import { handleError } from "@/lib/session";
import { IconAlert, IconChevronDown } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { Chip, Note, Segmented, Skeleton } from "@/components/ui";
import { EmptyState, ErrorState } from "@/components/states";

type Level = "campaigns" | "ad_groups" | "keywords" | "search_terms" | "products" | "asset_groups";

const LEVELS: { value: Level; label: string; name: (r: MetricRow) => string; sub: (r: MetricRow) => string; search: boolean }[] = [
  {
    value: "campaigns",
    label: "Campaigns",
    name: (r) => String(r.campaign ?? r.campaign_id),
    sub: (r) => [r.channel && titleCase(String(r.channel)), r.status && titleCase(String(r.status))].filter(Boolean).join(" · "),
    search: true,
  },
  { value: "ad_groups", label: "Ad groups", name: (r) => String(r.ad_group ?? r.ad_group_id), sub: (r) => String(r.campaign ?? ""), search: false },
  {
    value: "keywords",
    label: "Keywords",
    name: (r) => String(r.keyword ?? r.criterion_id ?? "—"),
    sub: (r) => [r.match_type && titleCase(String(r.match_type)), r.ad_group].filter(Boolean).join(" · "),
    search: false,
  },
  { value: "search_terms", label: "Search terms", name: (r) => String(r.search_term ?? "—"), sub: (r) => String(r.campaign ?? ""), search: true },
  { value: "products", label: "Products", name: (r) => String(r.product_title ?? r.product_item_id ?? "—"), sub: (r) => String(r.product_brand ?? ""), search: true },
  { value: "asset_groups", label: "Asset groups", name: (r) => String(r.asset_group ?? r.asset_group_id), sub: (r) => String(r.campaign ?? ""), search: false },
];

const COLUMNS: MetricKey[] = ["cost", "clicks", "ctr", "conversions", "cost_per_conversion", "conversions_value", "roas"];

export function CampaignsView({ workspaceId, range, account, head }: { workspaceId: string; range: Range; account: string; head: ReactNode }) {
  const [level, setLevel] = useState<Level>("campaigns");
  const [sort, setSort] = useState<{ by: MetricKey; desc: boolean }>({ by: "cost", desc: true });
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [limit, setLimit] = useState(50);
  const [env, setEnv] = useState<Envelope<MetricRow> & { total_rows?: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef("");
  const [retry, setRetry] = useState(0);
  const lv = LEVELS.find((l) => l.value === level)!;

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 300);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    const key = JSON.stringify([level, sort, debounced, limit, range.start, range.end, account]);
    latest.current = key;
    setLoading(true);
    api
      .metrics<Envelope<MetricRow> & { total_rows?: number }>(workspaceId, `rank/${level}`, {
        start: range.start,
        end: range.end,
        account: account || undefined,
        sort_by: sort.by,
        order: sort.desc ? "desc" : "asc",
        limit: String(limit),
        name_contains: lv.search && debounced ? debounced : undefined,
      })
      .then((e) => {
        if (latest.current !== key) return;
        setEnv(e);
        setError(null);
      })
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load this list.")))
      .finally(() => latest.current === key && setLoading(false));
  }, [workspaceId, level, sort, debounced, limit, range.start, range.end, account, lv.search, retry]);

  const rows = env?.results ?? [];
  const multiCurrency = env !== null && !env.currency;
  const filtered = !lv.search && query ? rows.filter((r) => `${lv.name(r)} ${lv.sub(r)}`.toLowerCase().includes(query.toLowerCase())) : rows;

  function header(k: MetricKey) {
    const active = sort.by === k;
    return (
      <th
        key={k}
        className="num sortable"
        aria-sort={active ? (sort.desc ? "descending" : "ascending") : undefined}
        onClick={() => setSort(active ? { by: k, desc: !sort.desc } : { by: k, desc: METRICS[k].direction !== "down" })}
        title={METRICS[k].tip}
      >
        {METRICS[k].label}
        {active && <IconChevronDown size={12} style={{ marginLeft: 3, verticalAlign: -1, transform: sort.desc ? undefined : "rotate(180deg)" }} />}
      </th>
    );
  }

  return (
    <>
      {head}
      <div className="stack">
        <div className="spread" style={{ flexWrap: "wrap" }}>
          <Segmented label="Level" value={level} options={LEVELS.map((l) => ({ value: l.value, label: l.label }))} onChange={(v) => setLevel(v)} />
          <input
            className="input"
            style={{ height: 34, maxWidth: 260, fontSize: 13.5 }}
            placeholder={`Find ${lv.label.toLowerCase()}…`}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Filter by name"
          />
        </div>
        {error && (
          <ErrorState title="Couldn't load this list" message={error} onRetry={() => setRetry((n) => n + 1)} />
        )}
        {env?.warnings.map((w) => (
          <Note key={w} icon={<IconAlert />}>
            {w}
          </Note>
        ))}
        <section hidden={!env && !!error} className={`card ${loading && env ? "stale" : ""}`} style={{ overflow: "hidden" }}>
          {!env && error ? null : !env ? (
            <div style={{ padding: 20 }} className="stack" aria-busy="true">
              <span className="sr-only">Loading…</span>
              {Array.from({ length: 6 }, (_, i) => (
                <Skeleton key={i} h={30} />
              ))}
            </div>
          ) : filtered.length === 0 ? (
            <EmptyState title="Nothing here for this period">
              {query ? "No names match your search." : `No ${lv.label.toLowerCase()} had impressions or spend in this period.`}
            </EmptyState>
          ) : (
            <div className="table-wrap scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th>{lv.label.replace(/s$/, "")}</th>
                    {COLUMNS.map(header)}
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((r, i) => {
                    const sub = lv.sub(r);
                    return (
                      <tr key={i}>
                        <td className="name" title={lv.name(r)}>
                          <span className="truncate" style={{ display: "block", maxWidth: 360 }}>
                            {lv.name(r)}
                          </span>
                          {(sub || multiCurrency) && (
                            <span className="cell-sub truncate" style={{ maxWidth: 360 }}>
                              {[sub, multiCurrency ? r.currency : null].filter(Boolean).join(" · ")}
                            </span>
                          )}
                        </td>
                        {COLUMNS.map((k) => (
                          <td key={k} className="num">
                            {METRICS[k].fmt(r[k], r.currency)}
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
                {Boolean(env.totals) && !query && (
                  <tfoot>
                    <tr>
                      <td style={{ fontWeight: 500, padding: "12px", borderTop: "1px solid var(--line-strong)" }}>
                        Total <span className="muted xsmall">{env.total_rows ?? rows.length} rows</span>
                      </td>
                      {COLUMNS.map((k) => (
                        <td key={k} className="num" style={{ fontWeight: 500, padding: "12px", borderTop: "1px solid var(--line-strong)" }}>
                          {METRICS[k].fmt((env.totals as Record<string, never>)[k], env.currency)}
                        </td>
                      ))}
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
          {env && rows.length >= limit && (
            <div className="card-foot">
              <span className="xsmall muted">
                Showing top {rows.length}
                {env.total_rows ? ` of ${env.total_rows}` : ""}
              </span>
              <button className="btn btn-secondary btn-sm" onClick={() => setLimit((l) => Math.min(l * 2, 200))} disabled={limit >= 200}>
                Show more
              </button>
            </div>
          )}
        </section>
        {multiCurrency && (
          <span className="xsmall muted">
            <Chip>Mixed currencies</Chip> Each row is in its account&apos;s currency; totals are not added together.
          </span>
        )}
      </div>
    </>
  );
}
