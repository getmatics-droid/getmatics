/*
 * Chats on the getmatics AI page. They stay in this browser (localStorage), one list per
 * person and workspace; the server never stores them. Signing out deletes them.
 */

import type { AskAnswer } from "./api";

export interface ChatTurn {
  question: string;
  answer: AskAnswer;
  account: string;
}

export interface Chat {
  id: string;
  updated: number;
  turns: ChatTurn[];
}

const PREFIX = "gm-chats-";
const MAX_CHATS = 20;

export const chatKey = (userId: string, workspaceId: string) => `${PREFIX}${userId}-${workspaceId}`;

/** null when the browser has no storage (private windows, storage blocked). */
export function loadChats(key: string): Chat[] | null {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return null;
  }
}

/** Newest first, the oldest dropped. Returns the list that was kept. */
export function saveChats(key: string, chats: Chat[]): Chat[] {
  const kept = [...chats].sort((a, b) => b.updated - a.updated).slice(0, MAX_CHATS);
  try {
    localStorage.setItem(key, JSON.stringify(kept));
  } catch {
    // Storage is full or blocked: the chat still works until the page is closed.
  }
  return kept;
}

export function clearChats() {
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith(PREFIX)) localStorage.removeItem(k);
  } catch {
    // Nothing was stored.
  }
}
