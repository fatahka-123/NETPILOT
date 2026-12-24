"use client";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer, useMapEvents } from "react-leaflet";
import { FIBRE_NAMES } from "@/lib/fibre";

const COLORS: Record<string, string> = { pop: "#0B1F4D", olt: "#7C3AED", closure: "#F59E0B", splitter: "#10B981", odb: "#1E7BFF", pole: "#94A3B8",
  customer: "#EF4444", trunk: "#7C3AED", distribution: "#1E7BFF", drop: "#10B981" };
const BUSIA: [number, number] = [0.4608, 34.1115];

type Props = {
  data: any;
  /** "point": a tap on the map gives its position. "cable": taps on points start/finish the cable, taps on the map add bends. */
  mode?: "point" | "cable" | null;
  onMapClick?: (lat: number, lng: number) => void;
  onPointClick?: (p: { id: number; name: string; lat: number; lng: number }) => void;
  draft?: [number, number][];
};

function Clicks({ on }: { on?: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => on?.(Number(e.latlng.lat.toFixed(6)), Number(e.latlng.lng.toFixed(6))) });
  return null;
}

export default function FiberMapView({ data, mode, onMapClick, onPointClick, draft }: Props) {
  const feats = data?.features || [];
  const pts = feats.filter((f: any) => f.geometry.type === "Point");
  const lines = feats.filter((f: any) => f.geometry.type === "LineString");
  const center: [number, number] = pts[0] ? [pts[0].geometry.coordinates[1], pts[0].geometry.coordinates[0]] : BUSIA;
  return (
    <div>
      <div className={`relative overflow-hidden rounded-2xl border border-slate-200 dark:border-white/10 ${mode ? "[&_.leaflet-container]:cursor-crosshair" : ""}`} style={{ height: 540 }}>
        {!feats.length && !mode && <div className="pointer-events-none absolute inset-x-0 top-4 z-[500] mx-auto w-fit rounded-xl bg-white/95 px-4 py-2 text-sm text-slate-600 shadow dark:bg-slate-900/95 dark:text-slate-300">
          Nothing drawn yet — press “Add point on map” and tap where your main site, closures and boxes are, then join them with “Draw cable”.</div>}
        <MapContainer center={center} zoom={pts.length ? 14 : 13} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
          <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {mode && <Clicks on={onMapClick} />}
          {lines.map((f: any, i: number) => {
            const cut = !!f.properties.cut;
            return (
              <Polyline key={`l${f.properties.id ?? i}`} positions={f.geometry.coordinates.map(([lng, lat]: number[]) => [lat, lng])}
                pathOptions={{ color: cut ? "#DC2626" : COLORS[f.properties.kind] || "#1E7BFF", weight: cut ? 7 : f.properties.kind === "trunk" ? 5 : 3, dashArray: cut ? "10 8" : undefined }}>
                <Popup>{cut && <b className="text-red-600">Likely fibre cut · </b>}{f.properties.name} · {FIBRE_NAMES[f.properties.kind] || f.properties.kind} · {f.properties.cores} cores{f.properties.length_m ? ` · ${f.properties.length_m.toLocaleString()} m` : ""}</Popup>
              </Polyline>);
          })}
          {draft && draft.length > 0 && <Polyline positions={draft} pathOptions={{ color: "#F59E0B", weight: 4, dashArray: "6 6" }} />}
          {pts.map((f: any, i: number) => {
            const p = f.properties, lat = f.geometry.coordinates[1], lng = f.geometry.coordinates[0];
            const dark = p.boxes > 0 && p.dark === p.boxes;
            return (
              <CircleMarker key={`p${p.id ?? i}`} center={[lat, lng]} radius={mode === "cable" ? 10 : 7} bubblingMouseEvents={false}
                pathOptions={{ color: dark ? "#DC2626" : COLORS[p.kind] || "#0B1F4D", fillOpacity: 0.6 }}
                eventHandlers={mode === "cable" ? { click: () => onPointClick?.({ id: p.id, name: p.name, lat, lng }) } : undefined}>
                {mode !== "cable" && <Popup>{p.name} · {FIBRE_NAMES[p.kind] || p.kind}
                  {p.ports ? <><br />Ports: {p.ports_used} / {p.ports}</> : null}
                  {p.boxes ? <><br />Fibre boxes: {p.boxes}{p.dark ? <b className="text-red-600"> · {p.dark} without light</b> : ""}</> : null}</Popup>}
              </CircleMarker>);
          })}
        </MapContainer>
      </div>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">{Object.entries(COLORS).map(([k, c]) => <span key={k} className="flex items-center gap-1"><span className={["trunk", "distribution", "drop"].includes(k) ? "h-1 w-4 rounded" : "h-2.5 w-2.5 rounded-full"} style={{ background: c }} />{FIBRE_NAMES[k]}</span>)}
        <span className="flex items-center gap-1"><span className="h-1 w-4 rounded border-t-2 border-dashed border-red-600" />Likely fibre cut</span></div>
    </div>
  );
}
