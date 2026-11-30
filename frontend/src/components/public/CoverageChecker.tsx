"use client";
import { Crosshair, MapPin } from "lucide-react";
import { useState } from "react";
import { post } from "@/lib/api";
import { Alert, Button, Field, Input } from "../ui";

const PLACES: Record<string, [number, number]> = {
  kitengela: [-1.4747, 36.959], syokimau: [-1.3622, 36.932], "athi river": [-1.456, 36.978], isinya: [-1.672, 36.836],
  rongai: [-1.396, 36.749], nairobi: [-1.286, 36.817], machakos: [-1.517, 37.263],
};

export default function CoverageChecker({ compact }: { compact?: boolean }) {
  const [place, setPlace] = useState("");
  const [coords, setCoords] = useState<[number, number] | null>(null);
  const [result, setResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [interest, setInterest] = useState({ name: "", phone: "" });
  const [registered, setRegistered] = useState(false);

  const check = async (c: [number, number]) => {
    setBusy(true); setErr("");
    try { setResult(await post("/coverage/check/", { latitude: c[0].toFixed(6), longitude: c[1].toFixed(6) })); setCoords(c); }
    catch (e: any) { setErr(e.message); }
    setBusy(false);
  };
  const byName = (e: React.FormEvent) => {
    e.preventDefault();
    const key = Object.keys(PLACES).find((k) => place.toLowerCase().includes(k));
    if (!key) { setErr("We couldn't find that area. Try a nearby town, or use your current location."); return; }
    check(PLACES[key]);
  };
  const locate = () => {
    if (!navigator.geolocation) { setErr("Location isn't available in this browser."); return; }
    navigator.geolocation.getCurrentPosition((p) => check([p.coords.latitude, p.coords.longitude]), () => setErr("Location permission was denied."));
  };
  const register = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await post("/coverage/demand/", { name: interest.name, phone: interest.phone, address: place || "Shared location",
        latitude: coords?.[0].toFixed(6), longitude: coords?.[1].toFixed(6) });
      setRegistered(true);
    } catch (e: any) { setErr(e.message); }
  };

  return (
    <div className={compact ? "" : "card p-6"}>
      <form onSubmit={byName} className="flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <MapPin className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <Input aria-label="Your area" placeholder="Enter your estate or town, e.g. Kitengela" value={place} onChange={(e) => setPlace(e.target.value)} className="pl-9" />
        </div>
        <Button type="submit" loading={busy}>Check coverage</Button>
        <Button type="button" variant="outline" onClick={locate}><Crosshair className="h-4 w-4" />Use my location</Button>
      </form>
      {err && <Alert tone="error" className="mt-3">{err}</Alert>}
      {result && (
        <div className="mt-4">
          {result.available ? (
            <Alert tone="success"><strong>{result.message}</strong> Zone: {result.zone}. <a href="/join" className="underline">Create your account</a> to request installation.</Alert>
          ) : registered ? (
            <Alert tone="success">Thanks! We've registered your interest and will notify you when NetPilot reaches your area.</Alert>
          ) : (
            <div className="space-y-3">
              <Alert tone="warning">{result.message}{result.planned && ` Expansion planned${result.expected_launch ? ` for ${result.expected_launch}` : ""}.`}</Alert>
              <form onSubmit={register} className="grid gap-2 sm:grid-cols-3">
                <Field label="Name"><Input required value={interest.name} onChange={(e) => setInterest({ ...interest, name: e.target.value })} /></Field>
                <Field label="Phone"><Input required type="tel" value={interest.phone} onChange={(e) => setInterest({ ...interest, phone: e.target.value })} /></Field>
                <div className="flex items-end"><Button type="submit" className="w-full">Register interest</Button></div>
              </form>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
