"use client";

/*
 * Shared screen states. Every module shows loading, empty, partial, stale, error,
 * reconnect and needs-connection the same way, with the same words.
 * Missing data is never drawn as zero: these states say what is missing and why.
 */

import { ReactNode } from "react";
import { ago } from "@/lib/format";
import { IconAlert, IconRefresh } from "./icons";
import { Empty, Note, Skeleton } from "./ui";

export type LoadingVariant = "page" | "kpis" | "table" | "list" | "card";

/** Skeleton shaped like what is coming. */
export function LoadingState({ variant = "card", rows = 5, label = "Loading" }: { variant?: LoadingVariant; rows?: number; label?: string }) {
  return (
    <div className="state-loading" aria-busy="true" aria-live="polite">
      <span className="sr-only">{label}…</span>
      {(variant === "page" || variant === "kpis") && (
        <div className="card card-pad kpi-row">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="stack" style={{ gap: 8 }}>
              <Skeleton h={12} w={70} />
              <Skeleton h={28} w={110} />
            </div>
          ))}
        </div>
      )}
      {variant === "page" && <Skeleton h={240} r={16} />}
      {(variant === "table" || variant === "list") && (
        <div className="card card-pad stack" style={{ gap: 10 }}>
          {variant === "table" && <Skeleton h={14} w="40%" />}
          {Array.from({ length: rows }, (_, i) => (
            <Skeleton key={i} h={variant === "table" ? 30 : 44} />
          ))}
        </div>
      )}
      {variant === "card" && (
        <div className="card card-pad stack" style={{ gap: 10 }}>
          <Skeleton h={18} w={160} />
          <Skeleton h={60} />
        </div>
      )}
    </div>
  );
}

/** Nothing to show yet, and what would change that. */
export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <Empty icon={icon} title={title} action={action}>
      {children}
    </Empty>
  );
}

/** A request failed. Says so plainly and offers a retry. */
export function ErrorState({ title = "Couldn't load this", message, onRetry }: { title?: string; message?: ReactNode; onRetry?: () => void }) {
  return (
    <Note
      tone="bad"
      icon={<IconAlert />}
      title={title}
      action={
        onRetry && (
          <button className="btn btn-secondary btn-sm" onClick={onRetry}>
            <IconRefresh /> Try again
          </button>
        )
      }
    >
      {message ?? "Something went wrong on our side. Your data is safe."}
    </Note>
  );
}

/** Some of the requested data is missing (not imported yet, or a source not connected). */
export function PartialState({ title = "Some data is incomplete", items, children }: { title?: string; items?: string[]; children?: ReactNode }) {
  return (
    <Note tone="neutral" icon={<IconAlert />} title={title}>
      {children}
      {items && items.length > 0 && (
        <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
          {items.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      )}
    </Note>
  );
}

/** Data exists but has not refreshed for a while. */
export function StaleState({ lastSynced, action }: { lastSynced: string | null; action?: ReactNode }) {
  return (
    <Note tone="warn" icon={<IconAlert />} title="Data may be out of date" action={action}>
      Last refreshed {lastSynced ? ago(lastSynced) : "never"}. Figures stop at the last import; nothing newer is shown as zero.
    </Note>
  );
}

/** The platform refused our access: someone must reconnect. */
export function ReconnectState({ source = "Google Ads", href, canManage, since, disconnected }: { source?: string; href: string; canManage: boolean; since?: string | null; disconnected?: boolean }) {
  return (
    <Note
      tone="bad"
      icon={<IconAlert />}
      title={disconnected ? `${source} is disconnected` : `${source} needs reconnecting`}
      action={
        canManage ? (
          <a className="btn btn-primary btn-sm" href={href}>
            Reconnect
          </a>
        ) : undefined
      }
    >
      {disconnected ? "Its data" : `${source} stopped accepting our access, so data`} is no longer refreshing{since ? ` (last import ${ago(since)})` : ""}.{canManage ? "" : " Ask a manager or admin to reconnect it."}
    </Note>
  );
}

/** Several platforms lost their connection: one note that names them all. */
export function ReconnectManyState({ sources, href, canManage }: { sources: string[]; href: string; canManage: boolean }) {
  const names = `${sources.slice(0, -1).join(", ")} and ${sources[sources.length - 1]}`;
  return (
    <Note
      tone="bad"
      icon={<IconAlert />}
      title={`${sources.length} tools need reconnecting`}
      action={
        canManage ? (
          <a className="btn btn-primary btn-sm" href={href}>
            Review and reconnect
          </a>
        ) : undefined
      }
    >
      {names} are no longer refreshing.{canManage ? "" : " Ask a manager or admin to reconnect them."}
    </Note>
  );
}

/** The module needs a source that is not connected to this workspace. */
export function NeedsConnectionState({ source = "Google Ads", href, canManage }: { source?: string; href: string; canManage: boolean }) {
  return (
    <Note
      tone="neutral"
      icon={<IconAlert />}
      title={`${source} is not connected yet`}
      action={
        canManage ? (
          <a className="btn btn-primary btn-sm" href={href}>
            Connect
          </a>
        ) : undefined
      }
    >
      {canManage ? "Nothing to show until data is imported." : "Ask a manager or admin to connect it. Nothing to show until then."}
    </Note>
  );
}
