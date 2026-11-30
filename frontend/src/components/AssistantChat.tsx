"use client";
import { Bot, Send, User } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { post } from "@/lib/api";
import { Button, DemoBadge, Input } from "./ui";

type Msg = { role: "user" | "assistant"; text: string; tools?: any[] };

export default function AssistantChat({ assistant = "customer", compact, publicMode, intro, contextPrefix = "" }: { assistant?: string; compact?: boolean; publicMode?: boolean; intro?: string; contextPrefix?: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([{ role: "assistant", text: intro || (assistant === "customer" ? "Hi! I can check your account, explain bills, troubleshoot your connection or connect you to an agent." : "How can I help?") }]);
  const [text, setText] = useState("");
  const [conv, setConv] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [msgs]);

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    const t = text;
    setText("");
    setMsgs((m) => [...m, { role: "user", text: t }]);
    if (publicMode) {
      setMsgs((m) => [...m, { role: "assistant", text: "Please sign in so I can securely look up your account. Meanwhile, try searching the help articles above." }]);
      return;
    }
    setBusy(true);
    try {
      const r = await post("/ai/chat/", { message: contextPrefix + t, assistant, conversation: conv });
      setConv(r.conversation_id);
      setDemo(r.is_demo_assistant);
      setMsgs((m) => [...m, { role: "assistant", text: r.reply, tools: r.tool_calls }]);
    } catch (err: any) {
      setMsgs((m) => [...m, { role: "assistant", text: `Sorry — ${err.message}` }]);
    }
    setBusy(false);
  };

  return (
    <div className="flex flex-col">
      <div className="mb-2 flex justify-end"><DemoBadge show={demo} label="Demo assistant (rule-based)" /></div>
      <div className={`space-y-3 overflow-y-auto pr-1 ${compact ? "max-h-80" : "h-[55vh]"}`} aria-live="polite">
        {msgs.map((m, i) => (
          <div key={i} className={`flex gap-2 ${m.role === "user" ? "justify-end" : ""}`}>
            {m.role === "assistant" && <div className="mt-1 rounded-full bg-electric-50 p-1.5 text-electric-600 dark:bg-electric-500/10"><Bot className="h-4 w-4" /></div>}
            <div className={`max-w-[85%] whitespace-pre-line rounded-2xl px-3.5 py-2.5 text-sm ${m.role === "user" ? "bg-electric-500 text-white" : "bg-slate-100 dark:bg-white/5"}`}>
              {m.text}
              {m.tools?.length ? <p className="mt-1 text-[11px] opacity-60">Used: {m.tools.map((x) => x.tool).join(", ")}</p> : null}
            </div>
            {m.role === "user" && <div className="mt-1 rounded-full bg-slate-200 p-1.5 dark:bg-white/10"><User className="h-4 w-4" /></div>}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={send} className="mt-3 flex gap-2">
        <Input aria-label="Message" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type your question…" />
        <Button type="submit" loading={busy} aria-label="Send"><Send className="h-4 w-4" /></Button>
      </form>
    </div>
  );
}
