"use client";
import "leaflet/dist/leaflet.css";
import { Circle, CircleMarker, MapContainer, Polygon, Popup, TileLayer } from "react-leaflet";

const COLORS: Record<string, string> = { live: "#1E7BFF", limited: "#F59E0B", planned: "#8B5CF6", survey: "#94A3B8", online: "#10B981", offline: "#EF4444" };

export default function CoverageMap({ zones = [], hotspots = [], points = [], height = 420 }: { zones?: any[]; hotspots?: any[]; points?: { lat: number; lng: number; label: string; status?: string }[]; height?: number }) {
  const center: [number, number] = zones[0]?.center_lat ? [Number(zones[0].center_lat), Number(zones[0].center_lng)] : [-1.45, 36.95];
  return (
    <div className="overflow-hidden rounded-2xl border border-slate-200 dark:border-white/10" style={{ height }}>
      <MapContainer center={center} zoom={11} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
        <TileLayer attribution='&copy; OpenStreetMap contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
        {zones.map((z) => z.polygon ? (
          <Polygon key={z.id} positions={(z.polygon[0] || z.polygon).map(([lng, lat]: number[]) => [lat, lng])} pathOptions={{ color: COLORS[z.status] }}><Popup>{z.name} — {z.status}</Popup></Polygon>
        ) : z.center_lat ? (
          <Circle key={z.id} center={[Number(z.center_lat), Number(z.center_lng)]} radius={(z.radius_km || 2) * 1000} pathOptions={{ color: COLORS[z.status], fillOpacity: 0.15 }}><Popup>{z.name} — {z.status}</Popup></Circle>
        ) : null)}
        {hotspots.filter((h) => h.latitude).map((h) => <CircleMarker key={`h${h.id}`} center={[Number(h.latitude), Number(h.longitude)]} radius={7} pathOptions={{ color: "#10B981" }}><Popup>Wi-Fi: {h.name}</Popup></CircleMarker>)}
        {points.map((p, i) => <CircleMarker key={`p${i}`} center={[p.lat, p.lng]} radius={6} pathOptions={{ color: COLORS[p.status || ""] || "#0B1F4D" }}><Popup>{p.label}</Popup></CircleMarker>)}
      </MapContainer>
    </div>
  );
}
