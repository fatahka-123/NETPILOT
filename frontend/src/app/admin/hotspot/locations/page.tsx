"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import { RouterConfig, SetupWizard } from "@/components/hotspot";
import { Alert, Button, PageHeader } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function Page() {
  const { can } = useAuth();
  const sp = useSearchParams();
  const [wizard, setWizard] = useState(false);
  const [config, setConfig] = useState<any>(null);
  const [made, setMade] = useState<any>(null);
  const [key, setKey] = useState(0);
  useEffect(() => { if (sp.get("new")) setWizard(true); }, [sp]);
  const manage = can("hotspot.manage");
  return (
    <div className="space-y-4">
      <PageHeader title="Hotspot locations" subtitle="Add, edit and monitor the places you sell Wi-Fi." actions={manage && <Button onClick={() => setWizard(true)}>New location</Button>} />
      {made && <Alert tone="success"><b>{made.name}</b> is live with {made.packages.length} package{made.packages.length === 1 ? "" : "s"}{made.router && <> on router <b>{made.router}</b></>}. Customers at this location can buy now on <a className="link" href={made.portal_url} target="_blank" rel="noreferrer">its Wi-Fi page</a>. Next: open <b>Router setup</b> on its row to configure the MikroTik.</Alert>}
      <ResourcePage key={key} title="Locations" endpoint="/hotspot/locations/" canEdit={manage}
        columns={[{ key: "name", label: "Location", render: (l: any) => <a className="link" href={`/wifi/${l.slug}`} target="_blank" rel="noreferrer">{l.name}</a> },
          { key: "venue_type", label: "Venue" }, statusCol(), { key: "router_name", label: "Router", render: (l: any) => l.router_name || l.router || "—" },
          { key: "packages", label: "Packages", render: (l: any) => (l.packages?.length ?? 0) }, { key: "free_minutes", label: "Free min/day" }, { key: "commission_percent", label: "Owner %" }]}
        actions={manage ? [{ label: "Router setup", onClick: (l: any) => setConfig(l) }] : []}
        fields={[{ name: "name", required: true }, { name: "venue_type", type: "select", options: ["mall", "restaurant", "campus", "transport", "estate", "public", "event", "other"] },
          { name: "router", type: "select", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } }, { name: "address", required: true }, { name: "latitude" }, { name: "longitude" },
          { name: "status", type: "select", options: ["online", "offline", "maintenance", "unknown"] }, { name: "is_public", type: "checkbox", label: "Show in nearby-hotspot search" },
          { name: "portal_title", label: "Sign-in page title" }, { name: "portal_welcome", label: "Welcome message" }, { name: "portal_color", label: "Brand colour" }, { name: "terms_url", label: "Terms page link", hint: "Optional, https:// only. Guests can open it before paying only if its website is listed under Extra free websites. Empty = NetPilot's terms page." },
          { name: "login_url", hint: "Optional; normally passed by the router automatically" }, { name: "free_minutes", type: "number" }, { name: "commission_percent", type: "number", label: "Venue owner's share %" },
          { name: "help_phone", label: "Help phone (shown on sign-in page)" }, { name: "help_note", label: "Help note" },
          { name: "advert_text", label: "Promotion banner on sign-in page" }, { name: "social_links", type: "json", label: "Social links", hint: '{"facebook": "https://…", "instagram": "https://…"}' },
          { name: "allow_device_pass", type: "checkbox", label: "Sell TV / device passes here" },
          { name: "allowed_free_devices", type: "textarea", label: "Free devices allowed", hint: "MAC addresses of the venue's own till, camera or access points that may be online without paying (one per line). Any other device getting free Wi-Fi on the router is flagged in Security & fraud." },
          { name: "allowed_free_sites", type: "textarea", label: "Extra free websites", hint: "Websites guests may open before paying, besides NetPilot and M-Pesa (one per line, e.g. kenyalaw.org). Anything else added to the router's free list is removed automatically every 5 minutes." },
          { name: "trusted_links", type: "textarea", label: "Trusted links", hint: "Router ports or bridges that may give out addresses outside the sign-in page: links to your other routers, staff or office networks (one per line, e.g. ether5 or bridge-office). Any other is reported as a side door." }]} />
      <SetupWizard open={wizard} onClose={() => setWizard(false)} onDone={(r) => { setWizard(false); setMade(r); setKey((k) => k + 1); }} />
      {config && <RouterConfig loc={config} onClose={() => setConfig(null)} />}
    </div>
  );
}
