import type { GoogleAdsStatus, HistoryState, RecentState, SyncState } from "./api";
import type { Tone } from "@/components/ui";

export const CONNECTION: Record<GoogleAdsStatus, [string, Tone]> = {
  not_connected: ["Not connected", "neutral"],
  connected: ["Connected", "good"],
  needs_reconnect: ["Reconnect needed", "bad"],
  error: ["Needs attention", "warn"],
  disconnected: ["Disconnected", "neutral"],
};

export const SYNC_STATE: Record<SyncState, [string, Tone]> = {
  waiting: ["Waiting", "neutral"],
  importing: ["Importing", "busy"],
  partial: ["Incomplete", "neutral"],
  up_to_date: ["Up to date", "good"],
  attention: ["Needs attention", "warn"],
};

export const RECENT_STATE: Record<RecentState, [string, Tone]> = {
  current: ["Current", "good"],
  updating: ["Updating", "busy"],
  behind: ["Behind", "warn"],
  failed: ["Failed", "bad"],
  blocked: ["Blocked", "bad"],
  waiting: ["Waiting", "neutral"],
};

export const HISTORY_STATE: Record<HistoryState | "not_applicable", [string, Tone]> = {
  complete: ["Complete", "good"],
  importing: ["Importing", "busy"],
  incomplete: ["Incomplete", "neutral"],
  paused: ["Paused", "neutral"],
  failed: ["Failed", "bad"],
  waiting: ["Waiting", "neutral"],
  not_applicable: ["Not used", "neutral"],
};
