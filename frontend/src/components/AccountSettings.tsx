"use client";
import { AppInstallCard } from "./AppInstall";
import WhatsAppLink from "@/components/WhatsAppLink";
import { CUSTOMER_ROLES } from "@/lib/portals";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import { AppearancePicker } from "@/components/ThemeSwitcher";
import { ResourceForm } from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Table, Tabs, useToast } from "@/components/ui";
import { api, del, patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { TelegramConnect } from "@/components/ops/Renewals";

function Security() {
  const { user, reload } = useAuth();
  const toast = useToast();
  const [uri, setUri] = useState("");
  const [code, setCode] = useState("");
  const sessions = useApi<any>("/accounts/sessions/");
  const history = useApi<any>("/accounts/security-history/");
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Change password">
        <ResourceForm submitLabel="Update password" fields={[{ name: "current_password", type: "password", required: true }, { name: "new_password", type: "password", required: true, hint: "At least 10 characters" }]}
          onSubmit={async (d) => { const r = await post("/accounts/change-password/", d); toast(r.detail); }} />
      </Card>
      <Card title="Two-factor authentication" subtitle="Use an authenticator app (Google Authenticator, Authy, 1Password).">
        {user?.mfa_enabled ? (
          <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await api("/accounts/mfa/", { method: "DELETE", json: { code } }); toast("2FA disabled"); reload(); } catch (x: any) { toast(x.message, "error"); } }}>
            <Badge tone="green">Enabled</Badge>
            <Field label="Enter a code to disable"><Input value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} /></Field>
            <Button type="submit" variant="danger">Disable 2FA</Button>
          </form>
        ) : uri ? (
          <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/accounts/mfa/", { code }); toast("2FA enabled"); setUri(""); reload(); } catch (x: any) { toast(x.message, "error"); } }}>
            <div className="inline-block rounded-xl bg-white p-3"><QRCodeSVG value={uri} size={160} /></div>
            <Field label="Code from your app"><Input value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} inputMode="numeric" /></Field>
            <Button type="submit">Confirm & enable</Button>
          </form>
        ) : <Button onClick={async () => setUri((await api("/accounts/mfa/")).otpauth_uri)}>Set up 2FA</Button>}
      </Card>
      <Card title="Active sessions" className="lg:col-span-2">
        <Table rows={sessions.data?.results ?? []} columns={[{ key: "user_agent", label: "Device", render: (s: any) => <span className="line-clamp-1 max-w-xs">{s.user_agent || "Unknown"}</span> },
          { key: "ip_address", label: "IP" }, { key: "created_at", label: "Signed in", render: (s: any) => dt(s.created_at) },
          { key: "x", label: "", render: (s: any) => <Button size="sm" variant="outline" onClick={async () => { await post(`/accounts/sessions/${s.id}/revoke/`); sessions.reload(); }}>Revoke</Button> }]} />
      </Card>
      <Card title="Security history" className="lg:col-span-2">
        <Table rows={(history.data?.results ?? history.data ?? []).slice(0, 20)} columns={[{ key: "event", label: "Event", render: (e: any) => <Badge>{e.event}</Badge> }, { key: "ip_address", label: "IP" }, { key: "created_at", label: "When", render: (e: any) => dt(e.created_at) }]} />
      </Card>
    </div>
  );
}

function Preferences() {
  const toast = useToast();
  const { data, setData } = useApi<any>("/notifications/preferences/");
  if (!data) return null;
  const toggle = async (k: string) => { const r = await patch("/notifications/preferences/", { [k]: !data[k] }); setData(r); toast("Preferences saved"); };
  return (
    <Card title="Notification preferences" subtitle="Security and billing alerts are always delivered in-app.">
      <div className="space-y-3">{[["sms_enabled", "SMS"], ["email_enabled", "Email"], ["whatsapp_enabled", "WhatsApp"], ["push_enabled", "Push notifications"], ["marketing_enabled", "Offers & news"]].map(([k, l]) => (
        <label key={k} className="flex items-center justify-between rounded-xl border border-slate-200 p-3 dark:border-white/10"><span>{l}</span><input type="checkbox" checked={!!data[k]} onChange={() => toggle(k)} className="h-5 w-5" /></label>))}</div>
    </Card>
  );
}

function Privacy() {
  const toast = useToast();
  const reqs = useApi<any>("/core/privacy-requests/");
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Your data rights" subtitle="Kenya Data Protection Act, 2019">
        <p className="mb-4 text-sm text-slate-500">Request a copy of your data, a correction, or deletion. Some records (e.g. payments) must be kept by law and will be anonymised.</p>
        <ResourceForm submitLabel="Submit request" fields={[{ name: "request_type", type: "select", required: true, options: [{ value: "export", label: "Export my data" }, { value: "correction", label: "Correct my data" }, { value: "deletion", label: "Delete my account" }, { value: "objection", label: "Object to processing" }] }, { name: "details", type: "textarea" }]}
          onSubmit={async (d) => { await post("/core/privacy-requests/", d); toast("Request submitted"); reqs.reload(); }} />
      </Card>
      <Card title="Your requests">
        <Table rows={reqs.data?.results ?? []} columns={[{ key: "request_type", label: "Type", render: (r: any) => <Badge tone="blue">{r.request_type}</Badge> }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> },
          { key: "created_at", label: "Submitted", render: (r: any) => dt(r.created_at) }, { key: "export_file", label: "", render: (r: any) => r.export_file ? <a className="link" href={r.export_file}>Download</a> : null }]} />
      </Card>
    </div>
  );
}

export function AccountContent() {
  const { user, reload } = useAuth();
  const toast = useToast();
  const [tab, setTab] = useState(() => {
    try { return new URLSearchParams(window.location.search).get("tab") || "profile"; } catch { return "profile"; }
  });
  return (
    <>
      <PageHeader title="My account" subtitle={user?.email} />
      <Tabs tabs={[{ value: "profile", label: "Profile" }, { value: "security", label: "Security" }, { value: "appearance", label: "Appearance" }, { value: "notifications", label: "Notifications" }, ...(user && CUSTOMER_ROLES.includes(user.role) ? [{ value: "whatsapp", label: "WhatsApp" }] : []), { value: "privacy", label: "Privacy" }]} value={tab} onChange={setTab} />
      {tab === "profile" && user && (
        <Card title="Profile">
          {!user.phone && <Alert tone="warning" className="mb-4">Add a phone number to receive SMS alerts and pay with M-Pesa.</Alert>}
          <ResourceForm initial={user} fields={[{ name: "first_name" }, { name: "last_name" }, { name: "phone", type: "tel" }, { name: "language", type: "select", options: [{ value: "en", label: "English" }, { value: "sw", label: "Kiswahili" }] }, { name: "marketing_consent", type: "checkbox", label: "Receive offers" }]}
            onSubmit={async (d) => { await patch("/accounts/me/", d); toast("Profile updated"); reload(); }} />
        </Card>
      )}
      {tab === "security" && <Security />}
      {tab === "appearance" && <Card title="Appearance" subtitle="Choose light, dark or follow your device, and a colour theme. Saved on this device." className="max-w-xl"><AppearancePicker /></Card>}
      {tab === "notifications" && <div className="max-w-2xl space-y-4"><AppInstallCard /><Card title="Telegram" subtitle="Get payment reminders and messages from us on Telegram."><TelegramConnect self /></Card><Preferences /></div>}
      {tab === "whatsapp" && <div className="max-w-2xl"><WhatsAppLink /></div>}
      {tab === "privacy" && <Privacy />}
    </>
  );
}
