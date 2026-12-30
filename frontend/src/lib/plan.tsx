"use client";

/*
 * What the open workspace's plan includes (backend getmatics/billing/plans.py decides and
 * enforces it; this only keeps pages from asking for what they won't get). "full" is
 * everything except Free and locked workspaces, and also while billing is switched off.
 */

import { createContext, useContext } from "react";
import type { Plan } from "./api";
import { addDays, iso } from "./format";

export const FREE_DAYS = 30;
const FULL: Plan = { name: "off", full: true };

interface Value {
  plan: Plan;
  /** The Billing page of this workspace. */
  billing: string;
}

const PlanContext = createContext<Value>({ plan: FULL, billing: "/app/" });
export const PlanProvider = PlanContext.Provider;
export const usePlan = () => useContext(PlanContext);

export function planValue(workspaceId: string, plan: Plan = FULL): Value {
  return { plan, billing: `/app/workspace/?id=${encodeURIComponent(workspaceId)}&tab=settings&section=billing` };
}

/** The first day Free shows: 30 complete days before today. */
export function firstFreeDay(): string {
  return iso(addDays(new Date(), -FREE_DAYS));
}
