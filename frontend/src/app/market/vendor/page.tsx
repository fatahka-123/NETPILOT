"use client";
import { useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Button, Card, ErrorState, Field, Input, Loading, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Register({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const terms = useApi<any>("/market/vendors/terms/");
  const [f, setF] = useState<any>({ vendor_type: "retailer", accept_terms: false });
  return (
    <Card title="Open your NetPilot Market store" subtitle="Vendors are verified before listings go live. Commission applies per category.">
      <form className="grid max-w-2xl gap-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/market/vendors/", f); toast("Application submitted"); onDone(); } catch (x: any) { toast(x.message, "error"); } }}>
        <Field label="Business name"><Input value={f.business_name || ""} onChange={(e) => setF({ ...f, business_name: e.target.value })} required /></Field>
        <Field label="Vendor type"><Select value={f.vendor_type} onChange={(e) => setF({ ...f, vendor_type: e.target.value })} options={[{ value: "retailer", label: "Product seller" }, { value: "professional", label: "Service professional" }, { value: "digital", label: "Digital products" }, { value: "software", label: "Software / hosting" }]} /></Field>
        <Field label="Phone"><Input value={f.phone || ""} onChange={(e) => setF({ ...f, phone: e.target.value })} required /></Field>
        <Field label="Email"><Input type="email" value={f.email || ""} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Location"><Input value={f.location || ""} onChange={(e) => setF({ ...f, location: e.target.value })} /></Field>
        <Field label="KRA PIN"><Input value={f.kra_pin || ""} onChange={(e) => setF({ ...f, kra_pin: e.target.value })} /></Field>
        <Field label="Business registration no."><Input value={f.business_registration || ""} onChange={(e) => setF({ ...f, business_registration: e.target.value })} /></Field>
        <Field label="M-Pesa payout number"><Input value={f.payout_phone || ""} onChange={(e) => setF({ ...f, payout_phone: e.target.value })} /></Field>
        <Field label="Description" className="sm:col-span-2"><Textarea value={f.description || ""} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
        {terms.data && <p className="whitespace-pre-line rounded-xl bg-slate-50 p-3 text-xs dark:bg-white/5 sm:col-span-2">{terms.data.terms || JSON.stringify(terms.data)}</p>}
        <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={f.accept_terms} onChange={(e) => setF({ ...f, accept_terms: e.target.checked })} required />I accept the vendor terms</label>
        <Button type="submit">Submit application</Button>
      </form>
    </Card>
  );
}

function Dashboard() {
  const { data, error, loading, reload } = useApi<any>("/market/vendors/dashboard/");
  if (loading) return <Loading />;
  if (error) return <Register onDone={reload} />;
  const v = data.vendor;
  return (
    <div className="space-y-6">
      {v.status !== "verified" && <Alert tone="warning">Store status: <b>{v.status}</b>. Listings become visible after verification.</Alert>}
      <div className="grid gap-4 sm:grid-cols-4"><Stat label="Sales" value={money(data.sales)} hint={`${data.orders} orders`} /><Stat label="Commission" value={money(data.commission)} tone="slate" /><Stat label="Open orders" value={data.open_orders} tone="amber" /><Stat label="Open quotes / messages" value={`${data.open_quotes} / ${data.inquiries}`} /></div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Low stock"><Table rows={data.low_stock} empty="All good." columns={[{ key: "name", label: "Listing" }, { key: "stock", label: "Stock" }]} /></Card>
        <Card title="Top listings"><Table rows={data.top_listings.map((t: any, i: number) => ({ id: i, ...t }))} columns={[{ key: "items__listing__name", label: "Listing" }, { key: "n", label: "Orders" }]} /></Card>
      </div>
    </div>
  );
}

export default function Vendor() {
  const { user } = useAuth();
  return <TabbedPage title="Vendor centre" tabs={[
    { value: "dashboard", label: "Dashboard", render: () => <Dashboard /> },
    { value: "listings", label: "Listings", render: () => <ResourcePage title="Listings" endpoint="/market/listings/?mine=1" createEndpoint="/market/listings/" lookup="slug" canCreate canEdit canDelete
      columns={[{ key: "name", label: "Listing" }, { key: "listing_type", label: "Type" }, { key: "price", label: "Price", render: (l: any) => kes(l.price) }, { key: "stock", label: "Stock" }, statusCol(), { key: "rejection_reason", label: "Moderator note" }]}
      fields={[{ name: "category", type: "select", required: true, optionsFrom: { endpoint: "/market/categories/", label: "name" } }, { name: "listing_type", type: "select", options: ["product", "service", "digital"] }, { name: "name", required: true }, { name: "sku" }, { name: "description", type: "textarea", required: true },
        { name: "price", type: "number", required: true }, { name: "compare_at_price", type: "number" }, { name: "stock", type: "number" }, { name: "images", type: "json", hint: 'List of image URLs, e.g. ["https://…/1.jpg"]' }, { name: "specifications", type: "json" }, { name: "service_area" }, { name: "warranty" }]}
      defaults={{ listing_type: "product", images: [], specifications: {} }} /> },
    { value: "orders", label: "Orders", render: () => <ResourcePage title="Orders" endpoint="/market/orders/?mine_as_vendor=1" filters={[{ name: "status", label: "Status", options: ["paid", "processing", "shipped", "delivered", "cancelled", "disputed"] }]}
      columns={[{ key: "number", label: "Order" }, { key: "items", label: "Items", render: (o: any) => o.items.map((i: any) => `${i.quantity}× ${i.name}`).join(", ") }, { key: "total", label: "Total", render: (o: any) => money(o.total) }, { key: "delivery_address", label: "Deliver to" }, { key: "delivery_phone", label: "Phone" }, statusCol(), dateCol("created_at", "Placed")]}
      actions={[{ label: "Processing", endpoint: (o: any) => `/market/orders/${o.id}/mark_processing/`, show: (o: any) => o.status === "paid" }, { label: "Dispatch", endpoint: (o: any) => `/market/orders/${o.id}/dispatch/`, show: (o: any) => ["paid", "processing"].includes(o.status), prompt: { field: "tracking_reference", label: "Tracking reference" } }]} /> },
    { value: "quotes", label: "Quote requests", render: () => <ResourcePage title="Quote requests" endpoint="/market/quotes/" columns={[{ key: "details", label: "Request" }, { key: "quantity", label: "Qty" }, statusCol(), { key: "quoted_amount", label: "Your quote" }]}
      actions={[{ label: "Send quote", endpoint: (q: any) => `/market/quotes/${q.id}/respond/`, show: (q: any) => q.status === "open", prompt: { field: "amount", label: "Quoted amount (KES)" } }]} /> },
    { value: "reviews", label: "Reviews", render: () => <VendorReviews /> },
    { value: "ads", label: "Promotions", render: () => <ResourcePage title="Advertisements" subtitle="Ads run after approval." endpoint="/market/ads/" canCreate columns={[{ key: "placement", label: "Placement" }, { key: "starts_at", label: "Starts" }, { key: "ends_at", label: "Ends" }, { key: "is_approved", label: "Approved", render: (a: any) => a.is_approved ? "Yes" : "Pending" }, { key: "impressions", label: "Views" }, { key: "clicks", label: "Clicks" }]}
      fields={[{ name: "listing", type: "select", optionsFrom: { endpoint: "/market/listings/?mine=1", label: "name" } }, { name: "placement", type: "select", options: [{ value: "homepage", label: "Market homepage" }, { value: "category", label: "Category page" }, { value: "portal", label: "Customer portal" }] }, { name: "starts_at", type: "datetime-local", required: true }, { name: "ends_at", type: "datetime-local", required: true }]} /> },
    { value: "payouts", label: "Payouts", render: () => <ResourcePage title="Payouts" endpoint="/market/payouts/" columns={[{ key: "gross", label: "Gross", render: (p: any) => money(p.gross) }, { key: "commission", label: "Commission", render: (p: any) => money(p.commission) }, { key: "net", label: "Net", render: (p: any) => money(p.net) }, statusCol(), { key: "reference", label: "Reference" }]} /> },
  ]} />;
}

function VendorReviews() {
  const d = useApi<any>("/market/vendors/dashboard/");
  if (d.error && !d.data) return <ErrorState error={d.error} retry={d.reload} />;
  if (!d.data) return <Loading />;
  return <ResourcePage title="Reviews" endpoint={`/market/reviews/?vendor=${d.data.vendor.id}`} columns={[{ key: "rating", label: "★" }, { key: "title", label: "Title" }, { key: "body", label: "Review" }, { key: "vendor_response", label: "Your response" }]}
      actions={[{ label: "Respond", endpoint: (r: any) => `/market/reviews/${r.id}/respond/`, show: (r: any) => !r.vendor_response, prompt: { field: "body", label: "Response" } }]} />;
}
