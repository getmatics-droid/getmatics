"use client";

/* What people see in place of something their plan does not include. */

import Link from "next/link";
import { ReactNode } from "react";
import { usePlan } from "@/lib/plan";
import { IconLock } from "./icons";
import { Empty, Note } from "./ui";

export function SeePro({ primary = false }: { primary?: boolean }) {
  return (
    <Link className={`btn ${primary ? "btn-primary" : "btn-secondary btn-sm"}`} href={usePlan().billing}>
      See Pro
    </Link>
  );
}

/** One line, for a part of a page. */
export function ProNote({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Note tone="neutral" icon={<IconLock />} title={title} action={<SeePro />}>
      {children}
    </Note>
  );
}

/** A whole page or card. */
export function ProCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card">
      <Empty icon={<IconLock size={20} />} title={title} action={<SeePro primary />}>
        {children}
      </Empty>
    </section>
  );
}
