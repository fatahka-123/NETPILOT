"use client";
/**
 * NetPilot's own question boxes, used instead of the browser's prompt()/confirm() — those are silently blocked on many
 * phones, installed web apps and embedded browsers, which made buttons look dead.
 *   const reason = await ask("Reason for suspension");          // null if cancelled
 *   if (await confirmAction("Delete this record?")) { … }
 */
import { useEffect, useState } from "react";
import { Button, Input, Modal, Textarea } from "./ui";

type Req = { kind: "ask" | "confirm"; message: string; initial?: string; multiline?: boolean; danger?: boolean;
  okLabel?: string; resolve: (v: any) => void };
let push: ((r: Req) => void) | null = null;

export function ask(message: string, opts: { initial?: string; multiline?: boolean; okLabel?: string } = {}): Promise<string | null> {
  return new Promise((resolve) => {
    if (!push) { resolve(typeof window !== "undefined" ? window.prompt(message, opts.initial ?? "") : null); return; }
    push({ kind: "ask", message, ...opts, resolve });
  });
}

export function confirmAction(message: string, opts: { danger?: boolean; okLabel?: string } = {}): Promise<boolean> {
  return new Promise((resolve) => {
    if (!push) { resolve(typeof window !== "undefined" ? window.confirm(message) : false); return; }
    push({ kind: "confirm", message, ...opts, resolve });
  });
}

export function DialogHost() {
  const [queue, setQueue] = useState<Req[]>([]);
  const [value, setValue] = useState("");
  useEffect(() => { push = (r) => setQueue((q) => [...q, r]); return () => { push = null; }; }, []);
  const cur = queue[0];
  useEffect(() => { if (cur) setValue(cur.initial ?? ""); }, [cur]);
  if (!cur) return null;
  const done = (v: any) => { cur.resolve(v); setQueue((q) => q.slice(1)); };
  const ok = () => done(cur.kind === "ask" ? value : true);
  return (
    <Modal open onClose={() => done(cur.kind === "ask" ? null : false)} title={cur.kind === "ask" ? cur.message : "Please confirm"}>
      <form onSubmit={(e) => { e.preventDefault(); if (cur.kind === "ask" && !value.trim()) return; ok(); }} className="space-y-4">
        {cur.kind === "confirm" && <p className="text-sm text-slate-600 dark:text-slate-300">{cur.message}</p>}
        {cur.kind === "ask" && (cur.multiline
          ? <Textarea autoFocus aria-label={cur.message} value={value} onChange={(e) => setValue(e.target.value)} />
          : <Input autoFocus aria-label={cur.message} value={value} onChange={(e) => setValue(e.target.value)} />)}
        <div className="flex gap-2">
          <Button type="submit" variant={cur.danger ? "danger" : "primary"} disabled={cur.kind === "ask" && !value.trim()}>{cur.okLabel || (cur.kind === "ask" ? "OK" : "Yes, go ahead")}</Button>
          <Button type="button" variant="outline" onClick={() => done(cur.kind === "ask" ? null : false)}>Cancel</Button>
        </div>
      </form>
    </Modal>
  );
}
