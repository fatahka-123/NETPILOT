"use client";
/** One switch for every password and secret key on screen (boxes you type in and ones NetPilot shows you).
 *  Hidden by default. Showing is never remembered (a reload hides them again) and hides itself after a minute,
 *  so a password is never left on screen by accident. Any eye flips all of them, like the money eye. */
import { useSyncExternalStore } from "react";

const SHOW_FOR_MS = 60_000;
const listeners = new Set<() => void>();
let shown = false;
let timer: ReturnType<typeof setTimeout> | null = null;

export function setSecretsShown(v: boolean) {
  shown = v;
  if (timer) clearTimeout(timer);
  if (v) timer = setTimeout(() => setSecretsShown(false), SHOW_FOR_MS);
  listeners.forEach((l) => l());
}
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

export function useSecretsShown(): [boolean, () => void] {
  const v = useSyncExternalStore(subscribe, () => shown, () => false);
  return [v, () => setSecretsShown(!v)];
}
