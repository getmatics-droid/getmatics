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

const LAST_WORKSPACE = "gm-last-workspace";

/** The workspace opened last on this browser. Only a hint: check that the person still has it. */
export function lastWorkspace(): string | null {
  try {
    return localStorage.getItem(LAST_WORKSPACE);
  } catch {
    return null; // storage blocked
  }
}

export function rememberWorkspace(id: string) {
  try {
    localStorage.setItem(LAST_WORKSPACE, id);
  } catch {
    // storage blocked: the first workspace is used instead
  }
}

export function allWorkspaces(me: Me) {
  return me.organizations.flatMap((o) => o.workspaces.map((w) => ({ ...w, organization: o })));
}
