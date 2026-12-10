"use client";
/** Pick a customer's location: search a place, tap the map (Map or Satellite), drag the pin, or use this phone's GPS. */
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { useEffect, useState } from "react";
import { LayersControl, MapContainer, Marker, TileLayer, useMap, useMapEvents } from "react-leaflet";

const pin = L.divIcon({ className: "", html: '<div style="width:22px;height:22px;border-radius:50% 50% 50% 0;background:#1E7BFF;border:3px solid white;transform:rotate(-45deg);box-shadow:0 1px 4px rgba(0,0,0,.4)"></div>', iconSize: [22, 22], iconAnchor: [11, 22] });

export function BaseLayers() {
  return (
    <LayersControl position="topright">
      <LayersControl.BaseLayer checked name="Map"><TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" /></LayersControl.BaseLayer>
      <LayersControl.BaseLayer name="Satellite"><TileLayer attribution="Imagery &copy; Esri, Maxar, Earthstar Geographics" url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" /></LayersControl.BaseLayer>
    </LayersControl>
  );
}

function Clicks({ onPick }: { onPick: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onPick(e.latlng.lat, e.latlng.lng) });
  return null;
}
function Fly({ to }: { to: [number, number] | null }) {
  const map = useMap();
  useEffect(() => { if (to) map.flyTo(to, Math.max(map.getZoom(), 16)); }, [to, map]);
  return null;
}

export default function LocationPicker({ value, onChange, height = 280 }: { value: string; onChange: (coords: string) => void; height?: number }) {
  const parsed = value.split(",").map((x) => parseFloat(x));
  const has = parsed.length === 2 && parsed.every((n) => !isNaN(n));
  const [fly, setFly] = useState<[number, number] | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const set = (lat: number, lng: number) => onChange(`${lat.toFixed(6)}, ${lng.toFixed(6)}`);
  const search = async () => {
    if (q.trim().length < 3) return;
    setMsg("Searching…");
    try {
      const r = await fetch(`https://nominatim.openstreetmap.org/search?format=json&limit=5&countrycodes=ke&q=${encodeURIComponent(q)}`, { headers: { "Accept-Language": "en" } });
      const d = await r.json();
      setHits(d); setMsg(d.length ? "" : "No place found — tap the map instead.");
    } catch { setMsg("Search isn't available right now — tap the map instead."); }
  };
  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <input className="input flex-1" placeholder="Search location (estate, town, landmark)…" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); search(); } }} aria-label="Search location" />
        <button type="button" className="rounded-xl border border-slate-200 px-3 text-sm dark:border-white/10" onClick={search}>Search</button>
        <button type="button" className="rounded-xl border border-slate-200 px-3 text-sm dark:border-white/10" onClick={() => {
          if (!navigator.geolocation) return setMsg("This device can't share its location.");
          setMsg("Getting this device's location…");
          navigator.geolocation.getCurrentPosition((p) => { set(p.coords.latitude, p.coords.longitude); setFly([p.coords.latitude, p.coords.longitude]); setMsg(""); },
            () => setMsg("Location permission was refused."), { enableHighAccuracy: true, timeout: 15000 });
        }}>Use my location</button>
      </div>
      {msg && <p className="text-xs text-slate-500">{msg}</p>}
      {hits.length > 0 && <div className="card max-h-40 overflow-y-auto p-1 text-sm">{hits.map((h) => (
        <button type="button" key={h.place_id} className="block w-full rounded px-2 py-1 text-left hover:bg-slate-50 dark:hover:bg-white/5"
          onClick={() => { const lat = +h.lat, lng = +h.lon; set(lat, lng); setFly([lat, lng]); setHits([]); }}>{h.display_name}</button>))}</div>}
      <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-white/10" style={{ height }}>
        <MapContainer center={has ? [parsed[0], parsed[1]] : [-1.45, 36.95]} zoom={has ? 16 : 11} style={{ height: "100%", width: "100%" }}>
          <BaseLayers />
          <Clicks onPick={set} />
          <Fly to={fly} />
          {has && <Marker position={[parsed[0], parsed[1]]} icon={pin} draggable eventHandlers={{ dragend: (e: any) => { const p = e.target.getLatLng(); set(p.lat, p.lng); } }} />}
        </MapContainer>
      </div>
      <p className="text-xs text-slate-500">Tap the map to drop the pin, or drag it to the exact house.</p>
    </div>
  );
}
