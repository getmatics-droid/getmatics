"use client";

/*
 * Invitation link: /app/invite/?token=... Signed-out visitors sign in first and come
 * back here; the server accepts only when the signed-in, verified email matches.
 */

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, NotSignedIn } from "@/lib/api";
import { Brand, FullPageLoading, workspaceHref } from "@/components/AppShell";
import { IconAlert } from "@/components/icons";
import { Note } from "@/components/ui";

function Invite() {
  const token = useSearchParams().get("token");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setError("This link is incomplete. Open the link from your invitation email again.");
      return;
    }
    api
      .acceptInvitation({ token })
      .then((r) => window.location.replace(r.workspace_id ? workspaceHref(r.workspace_id) : "/app/?all=1"))
      .catch((err) => {
        if (err instanceof NotSignedIn) {
          const next = `/app/invite/?token=${encodeURIComponent(token)}`;
          window.location.replace(`/auth/login?next=${encodeURIComponent(next)}`);
          return;
        }
        setError(err instanceof Error ? err.message : "Could not accept the invitation.");
      });
  }, [token]);

  if (!error) return <FullPageLoading />;
  return (
    <div style={{ maxWidth: 560, margin: "64px auto", padding: "0 20px" }} className="stack">
      <Brand />
      <Note
        tone="bad"
        icon={<IconAlert />}
        title="Could not accept the invitation"
        action={
          <span className="row" style={{ gap: 8 }}>
            <a className="btn btn-secondary btn-sm" href="/auth/logout">
              Sign in with another email
            </a>
            <a className="btn btn-ghost btn-sm" href="/app/">
              Open getmatics
            </a>
          </span>
        }
      >
        {error}
      </Note>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <Invite />
    </Suspense>
  );
}
