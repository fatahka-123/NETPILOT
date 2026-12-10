"use client";
/** One switch for every money amount on screen: turn off any eye and all income figures hide; turn any on and
 *  they all show again. Remembered on this browser and kept in step across open tabs. */
import { useEffect, useState } from "react";
import { moneyState, moneyText } from "./format";

const KEY = "np-hide-money";
const EVENT = "np-hide-money";

if (typeof window !== "undefined") moneyState.set(read());

function read(): boolean {
  try {
    const v = localStorage.getItem(KEY);
    if (v !== null) return v === "1";
    // older per-figure switches: if either amount was hidden, keep amounts hidden
    return localStorage.getItem("np-hide-income-today") === "1" || localStorage.getItem("np-hide-income-month") === "1";
  } catch { return false; }
}

export function setMoneyHidden(hidden: boolean) {
  try {
    localStorage.setItem(KEY, hidden ? "1" : "0");
    localStorage.removeItem("np-hide-income-today");
    localStorage.removeItem("np-hide-income-month");
  } catch { /* private mode: still applies to this page */ }
  moneyState.set(hidden);
  window.dispatchEvent(new CustomEvent(EVENT, { detail: hidden }));
}

export function useHideMoney() {
  const [hidden, setHidden] = useState(() => moneyState.hidden);
  useEffect(() => {
    setHidden(read());
    const mine = (e: Event) => setHidden(!!(e as CustomEvent).detail);
    const other = (e: StorageEvent) => { if (e.key === KEY) { moneyState.set(e.newValue === "1"); setHidden(e.newValue === "1"); } };
    window.addEventListener(EVENT, mine);
    window.addEventListener("storage", other);
    return () => { window.removeEventListener(EVENT, mine); window.removeEventListener("storage", other); };
  }, []);
  const money = (v: any) => moneyText(v); // re-drawn by this component when the switch changes
  return { hidden, toggle: () => setMoneyHidden(!hidden), money };
}
