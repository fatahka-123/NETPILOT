"use client";
/** The 1-5 rating link sent on WhatsApp after a support ticket is resolved — no login needed, one use. */
import { CheckCircle2, Star } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Button, Loading, Textarea } from "@/components/ui";
import { post } from "@/lib/api";
import { useApi } from "@/lib/hooks";

const WORDS = ["", "Very poor", "Poor", "Okay", "Good", "Excellent"];

export default function Rate() {
  const { token } = useParams<{ token: string }>();
  const { data, loading, error } = useApi<any>(`/support/rate/${token}/`);
  const [stars, setStars] = useState(0);
  const [hover, setHover] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [msg, setMsg] = useState("");
  if (loading) return <Loading />;
  const send = async () => {
    setBusy(true); setMsg("");
    try { await post(`/support/rate/${token}/`, { rating: stars, comment }); setDone(true); }
    catch (e: any) { setMsg(e.message); }
    finally { setBusy(false); }
  };
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 dark:bg-charcoal-900">
      <div className="mx-auto max-w-md card p-6 text-center">
        <p className="text-sm font-semibold text-electric-600">NetPilot support</p>
        {error ? <Alert tone="error" className="mt-4">{error.message || "This rating link isn't valid."}</Alert>
          : done || data?.rated ? (
            <div className="mt-6"><CheckCircle2 className="mx-auto h-12 w-12 text-emerald-500" /><h1 className="mt-3 text-xl font-semibold">Thank you!</h1>
              <p className="mt-1 text-sm text-slate-500">Your rating for ticket {data?.number} helps us get better. Asante!</p></div>
          ) : data?.open ? (
            <Alert tone="info" className="mt-4">Ticket {data.number} is still being worked on. You can rate it once it's resolved.</Alert>
          ) : (
            <>
              <h1 className="mt-2 text-xl font-semibold">How did we do?</h1>
              <p className="mt-1 text-sm text-slate-500">Ticket {data?.number}: {data?.subject}</p>
              <div className="mt-6 flex justify-center gap-1" role="radiogroup" aria-label="Rating" onMouseLeave={() => setHover(0)}>
                {[1, 2, 3, 4, 5].map((n) => (
                  <button key={n} type="button" role="radio" aria-checked={stars === n} aria-label={`${n} star${n > 1 ? "s" : ""}`}
                    onClick={() => setStars(n)} onMouseEnter={() => setHover(n)} className="p-1">
                    <Star className={`h-10 w-10 transition ${(hover || stars) >= n ? "fill-amber-400 text-amber-400" : "text-slate-300"}`} />
                  </button>))}
              </div>
              <p className="mt-1 h-5 text-sm font-medium">{WORDS[hover || stars]}</p>
              <Textarea className="mt-4" rows={3} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Anything to add? (optional)" maxLength={500} />
              {msg && <Alert tone="error" className="mt-3">{msg}</Alert>}
              <Button className="mt-4 w-full" disabled={!stars || busy} onClick={send}>{busy ? "Sending…" : "Send rating"}</Button>
            </>)}
      </div>
    </main>
  );
}
