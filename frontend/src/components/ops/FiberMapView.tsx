"use client";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer } from "react-leaflet";
import { FIBRE_NAMES } from "@/lib/fibre";

const COLORS: Record<string, string> = { pop: "#0B1F4D", olt: "#7C3AED", closure: "#F59E0B", splitter: "#10B981", odb: "#1E7BFF", pole: "#94A3B8",
  customer: "#EF4444", trunk: "#7C3AED", distribution: "#1E7BFF", drop: "#10B981" };


export default function FiberMapView({ data }: { data: any }) {
  const feats = data?.features || [];
  const pts = feats.filter((f: any) => f.geometry.type === "Point");
  const center: [number, number] = pts[0] ? [pts[0].geometry.coordinates[1], pts[0].geometry.coordinates[0]] : [-1.45, 36.95];
  return (
    <div>
      <div className="relative overflow-hidden rounded-2xl border border-slate-200 dark:border-white/10" style={{ height: 540 }}>
        {!feats.length && <div className="pointer-events-none absolute inset-x-0 top-4 z-[500] mx-auto w-fit rounded-xl bg-white/95 px-4 py-2 text-sm text-slate-600 shadow dark:bg-slate-900/95 dark:text-slate-300">
          Nothing drawn yet — add your points (main site, closures, boxes) in the Points tab, then join them in Cables.</div>}
        <MapContainer center={center} zoom={13} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
          <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {feats.filter((f: any) => f.geometry.type === "LineString").map((f: any, i: number) => (
            <Polyline key={`l${i}`} positions={f.geometry.coordinates.map(([lng, lat]: number[]) => [lat, lng])} pathOptions={{ color: COLORS[f.properties.kind] || "#1E7BFF", weight: f.properties.kind === "trunk" ? 5 : 3 }}>
              <Popup>{f.properties.name} · {FIBRE_NAMES[f.properties.kind] || f.properties.kind} · {f.properties.cores} cores{f.properties.length_m ? ` · ${f.properties.length_m.toLocaleString()} m` : ""}</Popup></Polyline>))}
          {pts.map((f: any, i: number) => (
            <CircleMarker key={`p${i}`} center={[f.geometry.coordinates[1], f.geometry.coordinates[0]]} radius={7} pathOptions={{ color: COLORS[f.properties.kind] || "#0B1F4D" }}>
              <Popup>{f.properties.name} · {FIBRE_NAMES[f.properties.kind] || f.properties.kind}</Popup></CircleMarker>))}
        </MapContainer>
      </div>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">{Object.entries(COLORS).map(([k, c]) => <span key={k} className="flex items-center gap-1"><span className={["trunk", "distribution", "drop"].includes(k) ? "h-1 w-4 rounded" : "h-2.5 w-2.5 rounded-full"} style={{ background: c }} />{FIBRE_NAMES[k]}</span>)}</div>
    </div>
  );
}
