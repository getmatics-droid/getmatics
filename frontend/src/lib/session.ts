"use client";

import { useCallback, useEffect, useState } from "react";
import { api, Me, NotSignedIn } from "./api";

export function goToSignIn() {
  window.location.href = "/auth/login";
}

/** Errors from any API call: a lapsed session goes back to sign-in, the rest become a message. */
export function handleError(err: unknown, fallback = "Something went wrong."): string | null {
  if (err instanceof NotSignedIn) {
    goToSignIn();
    return null;
  }
  return err instanceof Error ? err.message : fallback;
}

export function useMe() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try {
      const m = await api.me();
      setMe(m);
      return m;
    } catch (err) {
      setError(handleError(err, "Could not load your account."));
      return null;
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { me, error, reload };
}

export function allWorkspaces(me: Me) {
  return me.organizations.flatMap((o) => o.workspaces.map((w) => ({ ...w, organization: o })));
}
