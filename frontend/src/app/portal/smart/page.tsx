"use client";
import { Lightbulb, Lock, Plug, Power } from "lucide-react";
import { useState } from "react";
import ResourcePage from "@/components/ResourcePage";
import { Badge, Button, Card, DemoBadge, Empty, Loading, PageHeader, Select, Tabs, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const ICON: any = { light: Lightbulb, plug: Plug, lock: Lock };

export default function Smart() {
  const toast = useToast();
  const props = useApi<any>("/smartliving/properties/");
  const [pid, setPid] = useState<string>("");
  const [tab, setTab] = useState("devices");
  const id = pid || props.data?.results?.[0]?.id;
  const dash = useApi<any>(id ? `/smartliving/properties/${id}/dashboard/` : null, [id]);
  if (props.loading) return <Loading />;
  if (!props.data?.results?.length) return <div><PageHeader title="Smart living" /><ResourcePage title="Properties" endpoint="/smartliving/properties/" canCreate columns={[{ key: "name", label: "Name" }]} fields={[{ name: "name", required: true }, { name: "property_type", type: "select", options: ["home", "apartment", "office", "rental"] }]} createLabel="Add property" /></div>;
  const cmd = async (d: any, command: string) => { try { await post(`/smartliving/devices/${d.id}/command/`, { command }); dash.reload(); } catch (e: any) { toast(e.message, "error"); } };
  return (
    <div>
      <PageHeader title="Smart living" actions={<><DemoBadge show={dash.data?.simulated} label="Demo hub (simulated devices)" /><Select aria-label="Property" value={id} onChange={(e) => setPid(e.target.value)} options={props.data.results.map((p: any) => ({ value: p.id, label: p.name }))} /></>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "devices", label: "Rooms & devices" }, { value: "automations", label: "Automations" }, { value: "members", label: "Members & guests" }, { value: "manage", label: "Manage devices" }]} />
      {tab === "devices" && (dash.loading || !dash.data ? <Loading /> : (
        <div className="space-y-6">
          {dash.data.rooms.map((r: any) => (
            <Card key={r.id} title={r.name}>
              {r.devices.length ? <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{r.devices.map((d: any) => {
                const I = ICON[d.device_type] || Power;
                const on = d.state?.on || d.state?.locked;
                return (
                  <div key={d.id} className="flex items-center justify-between rounded-xl border border-slate-200 p-4 dark:border-white/10">
                    <div className="flex items-center gap-3"><I className={`h-6 w-6 ${on ? "text-electric-500" : "text-slate-400"}`} /><div><p className="font-medium">{d.name}</p><p className="text-xs text-slate-500">{d.device_type.replace("_", " ")}{d.battery_percent != null && ` · ${d.battery_percent}% battery`}</p></div></div>
                    {d.device_type === "lock" ? <Button size="sm" variant="outline" onClick={() => cmd(d, d.state?.locked ? "unlock" : "lock")}>{d.state?.locked ? "Unlock" : "Lock"}</Button>
                      : ["light", "plug"].includes(d.device_type) ? <Button size="sm" variant={on ? "primary" : "outline"} onClick={() => cmd(d, "toggle")}>{on ? "On" : "Off"}</Button>
                      : <Badge>{d.is_online ? "online" : "offline"}</Badge>}
                  </div>);
              })}</div> : <p className="text-sm text-slate-500">No devices in this room.</p>}
            </Card>
          ))}
          <Card title="Recent events"><ul className="space-y-1 text-sm">{dash.data.recent_events.map((e: any) => <li key={e.id}>{dt(e.at)} — device #{e.device}: {e.event} {e.is_simulated && <Badge tone="violet">simulated</Badge>}</li>)}</ul></Card>
        </div>
      ))}
      {tab === "automations" && <ResourcePage title="Automations" endpoint={`/smartliving/automations/?property=${id}`} canCreate canEdit canDelete defaults={{ property: id, is_active: true }}
        columns={[{ key: "name", label: "Name" }, { key: "trigger_type", label: "Trigger", render: (a: any) => <Badge tone="blue">{a.trigger_type}</Badge> }, { key: "last_run_at", label: "Last run", render: (a: any) => dt(a.last_run_at) }]}
        actions={[{ label: "Run now", endpoint: (a: any) => `/smartliving/automations/${a.id}/run/` }]}
        fields={[{ name: "property", label: "Home", type: "select", required: true, optionsFrom: { endpoint: "/smartliving/properties/", label: "name" } }, { name: "name", required: true }, { name: "trigger_type", type: "select", options: ["schedule", "motion", "door_open", "device_state", "sunset", "manual"] },
          { name: "trigger_device", type: "select", optionsFrom: { endpoint: `/smartliving/devices/?property=${id}`, label: "name" } }, { name: "schedule_time", placeholder: "19:00" }, { name: "schedule_days", type: "json", placeholder: '["mon","tue"]' },
          { name: "conditions", type: "json", placeholder: '[{"type":"time_between","from":"18:00","to":"23:00"}]' }, { name: "actions", type: "json", required: true, placeholder: '[{"device": 1, "command": "turn_on"}]' }, { name: "notify", type: "checkbox" }, { name: "is_active", type: "checkbox" }]} />}
      {tab === "members" && <ResourcePage title="Members & guests" endpoint="/smartliving/members/" canCreate canDelete defaults={{ property: id }} columns={[{ key: "user_name", label: "Person" }, { key: "role", label: "Role", render: (m: any) => <Badge tone="blue">{m.role}</Badge> }, { key: "access_expires_at", label: "Expires", render: (m: any) => dt(m.access_expires_at) }]}
        fields={[{ name: "property", label: "Home", type: "select", required: true, optionsFrom: { endpoint: "/smartliving/properties/", label: "name" } }, { name: "user", label: "Their email or phone", required: true, hint: "They need a NetPilot account" }, { name: "role", type: "select", options: ["admin", "member", "guest", "tenant"] }, { name: "can_control_locks", type: "checkbox" }, { name: "access_expires_at", type: "datetime-local" }]} />}
      {tab === "manage" && <ResourcePage title="Devices" endpoint={`/smartliving/devices/?property=${id}`} canCreate canEdit canDelete defaults={{ property: id }} columns={[{ key: "name", label: "Name" }, { key: "device_type", label: "Type" }, { key: "protocol", label: "Protocol" }, { key: "entity_id", label: "Hub entity" }]}
        fields={[{ name: "property", label: "Home", type: "select", required: true, optionsFrom: { endpoint: "/smartliving/properties/", label: "name" } }, { name: "room", type: "select", optionsFrom: { endpoint: "/smartliving/rooms/", label: "name" } }, { name: "name", required: true },
          { name: "device_type", type: "select", options: ["light", "plug", "camera", "doorbell", "sensor_motion", "sensor_door", "sensor_temp", "thermostat", "lock"] }, { name: "protocol", type: "select", options: ["matter", "wifi", "zigbee", "zwave", "thread"] }, { name: "manufacturer" }, { name: "entity_id", hint: "Home Assistant entity id, e.g. light.living_room" }]} />}
    </div>
  );
}
