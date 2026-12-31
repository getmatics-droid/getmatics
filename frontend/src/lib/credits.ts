"use client";

/*
 * The question credits left on the Free plan, shared by the pill at the top of every page
 * and the places that spend them, so the pill counts down as soon as a question is answered.
 */

import { useEffect, useState } from "react";
import { api, Credits } from "./api";

const known = new Map<string, Credits | null>();
const listeners = new Set<() => void>();

export function publishCredits(workspaceId: string, credits: Credits | null) {
  known.set(workspaceId, credits);
  listeners.forEach((f) => f());
}

export const creditsLeft = (c: Credits) => c.weekly_left + c.earned;

/** null while unknown, and on plans that do not count credits. */
export function useCredits(workspaceId: string, on: boolean): Credits | null {
  const [, redraw] = useState(0);
  useEffect(() => {
    if (!on) return;
    const f = () => redraw((n) => n + 1);
    listeners.add(f);
    api
      .askStatus(workspaceId)
      .then((s) => publishCredits(workspaceId, s.credits ?? null))
      .catch(() => undefined);
    return () => {
      listeners.delete(f);
    };
  }, [workspaceId, on]);
  return on ? (known.get(workspaceId) ?? null) : null;
}
