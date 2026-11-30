"use client";
import { useState } from "react";
import { Badge, Button, Card, Input, PageHeader, Table } from "@/components/ui";
import { get, post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi, usePoll } from "@/lib/hooks";

export default function Chats() {
  const list = useApi<any>("/support/chats/?status=waiting");
  const mine = useApi<any>("/support/chats/?status=active");
  const [active, setActive] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [text, setText] = useState("");
  usePoll(async () => { list.reload(); mine.reload(); if (active) setMsgs(await get(`/support/chats/${active.id}/messages/`)); return false; }, 4000, true);
  return (
    <div>
      <PageHeader title="Live chats" />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6">
          <Card title="Waiting"><Table rows={list.data?.results ?? []} empty="No one waiting." columns={[{ key: "topic", label: "Topic" }, { key: "created_at", label: "Since", render: (c: any) => dt(c.created_at) }, { key: "x", label: "", render: (c: any) => <Button size="sm" onClick={async () => { const s = await post(`/support/chats/${c.id}/accept/`); setActive(s); list.reload(); mine.reload(); }}>Accept</Button> }]} /></Card>
          <Card title="My active chats"><Table rows={mine.data?.results ?? []} onRowClick={(c: any) => setActive(c)} columns={[{ key: "topic", label: "Topic" }, { key: "status", label: "", render: (c: any) => <Badge>{c.status}</Badge> }]} /></Card>
        </div>
        <Card className="lg:col-span-2" title={active ? `Chat #${active.id}` : "Select a chat"} action={active && <Button size="sm" variant="outline" onClick={async () => { await post(`/support/chats/${active.id}/close/`); setActive(null); mine.reload(); }}>End chat</Button>}>
          {active && <><div className="h-80 space-y-2 overflow-y-auto">{msgs.map((m) => <div key={m.id} className={`rounded-lg p-2 text-sm ${m.author === active.agent ? "ml-12 bg-electric-50 dark:bg-electric-500/10" : "mr-12 bg-slate-100 dark:bg-white/5"}`}>{m.body}</div>)}</div>
            <form className="mt-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post(`/support/chats/${active.id}/send/`, { body: text }); setText(""); setMsgs(await get(`/support/chats/${active.id}/messages/`)); }}><Input value={text} onChange={(e) => setText(e.target.value)} aria-label="Message" required /><Button type="submit">Send</Button></form></>}
        </Card>
      </div>
    </div>
  );
}
