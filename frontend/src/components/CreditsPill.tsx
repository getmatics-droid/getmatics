"use client";

/* The question credits left on the Free plan, at the top right of every workspace page. */

import Link from "next/link";
import { fmtDay } from "@/lib/format";
import { creditsLeft, useCredits } from "@/lib/credits";
import { usePlan } from "@/lib/plan";
import { IconSpark } from "./icons";

export function CreditsPill({ workspaceId }: { workspaceId: string }) {
  const { plan, billing } = usePlan();
  const credits = useCredits(workspaceId, !plan.full);
  if (!credits) return null;
  const left = creditsLeft(credits);
  return (
    <Link
      className={`credits-pill ${left === 0 ? "out" : ""}`}
      href={billing}
      title={`One question to getmatics AI uses one credit. ${credits.weekly} new ones on ${fmtDay(credits.resets_on)}.`}
    >
      <IconSpark size={14} /> {left} credit{left === 1 ? "" : "s"} left
    </Link>
  );
}
