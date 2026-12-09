import type { GoogleAdsStatus, SyncState } from "./api";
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
  up_to_date: ["Up to date", "good"],
  attention: ["Needs attention", "warn"],
};
