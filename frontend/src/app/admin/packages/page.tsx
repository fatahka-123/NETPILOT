"use client";
import { validity } from "@/components/plans";
import ResourcePage from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { date, kes } from "@/lib/format";

const CATEGORIES = ["internet", "hotspot", "cloud", "academy", "business_service", "security", "marketplace_service", "smart_living", "installation", "equipment", "entertainment", "vendor_plan", "community_ad"];

export default function Packages() {
  const { can } = useAuth();
  const m = can("catalog.manage");
  return <TabbedPage title="Packages & product catalog" subtitle="One shared catalog for every NetPilot service: one-time, recurring, usage-based and partner-billed." tabs={[
    { value: "products", label: "Products & packages", render: () => <ResourcePage title="Products" endpoint="/catalog/products/" canCreate={m} canEdit={m} createLabel="New product"
      filters={[{ name: "category", label: "Category", options: CATEGORIES }, { name: "audience", label: "Audience", options: ["all", "residential", "business", "institutional", "student", "gaming"] }, { name: "billing_period", label: "Period", options: ["hour", "day", "week", "month", "quarter", "year", "once"] }]}
      columns={[{ key: "name", label: "Name", render: (p: any) => <span><span className="font-medium">{p.name}</span><span className="block font-mono text-xs text-slate-500">{p.code}</span></span> },
        { key: "category", label: "Category", render: (p: any) => <Badge tone="blue">{p.category}</Badge> }, { key: "price", label: "Price", render: (p: any) => p.category === "hotspot" && p.duration_minutes ? `${kes(p.price)} · ${validity(p.duration_minutes)}` : `${kes(p.price)}/${p.billing_period}` },
        { key: "internet", label: "Speed", render: (p: any) => p.internet ? `${Number(p.internet.download_mbps)}/${Number(p.internet.upload_mbps)} Mbps${p.internet.fup_threshold_gb ? ` · FUP ${p.internet.fup_threshold_gb}GB` : ""}` : "—" },
        { key: "is_active", label: "Status", render: (p: any) => <Badge>{p.is_active ? "active" : "offline"}</Badge> }]}
      defaults={{ is_active: true, is_public: true, billing_type: "recurring", billing_period: "month", currency: "KES" }}
      fields={[{ name: "code", required: true, hint: "URL-safe identifier" }, { name: "name", required: true }, { name: "category", type: "select", required: true, options: CATEGORIES }, { name: "audience", type: "select", options: ["all", "residential", "business", "institutional", "student", "gaming"] },
        { name: "price", type: "number", required: true }, { name: "setup_fee", type: "number" }, { name: "billing_type", type: "select", options: ["one_time", "recurring", "usage", "partner_billed"] }, { name: "billing_period", type: "select", options: ["hour", "day", "week", "month", "quarter", "year", "once"] },
        { name: "duration_minutes", type: "number", hint: "Service time per purchase (0 = from period)" }, { name: "available_from", type: "datetime-local" }, { name: "available_until", type: "datetime-local" },
        { name: "is_active", type: "checkbox" }, { name: "is_public", type: "checkbox" }, { name: "is_featured", type: "checkbox" }, { name: "sort_order", type: "number" },
        { name: "description", type: "textarea" }, { name: "features", type: "json", placeholder: '["Unlimited data","24/7 support"]' },
        { name: "internet", type: "json", label: "Internet profile (for internet/hotspot)", placeholder: '{"service_type":"pppoe","download_mbps":20,"upload_mbps":10,"fup_threshold_gb":null,"max_devices":null,"grace_hours":null}' },
        { name: "available_zones", type: "json", hint: "Coverage zone IDs, e.g. [1,2] (empty = everywhere)" }]} /> },
    { value: "bundles", label: "Bundles", render: () => <ResourcePage title="Bundles" endpoint="/catalog/bundles/" canCreate={m} canEdit={m} canDelete={m}
      columns={[{ key: "name", label: "Name" }, { key: "price", label: "Price", render: (b: any) => kes(b.price) }, { key: "savings", label: "Savings", render: (b: any) => kes(b.savings) }, { key: "is_active", label: "Active", render: (b: any) => b.is_active ? "Yes" : "No" }]}
      fields={[{ name: "code", required: true }, { name: "name", required: true }, { name: "price", type: "number", required: true }, { name: "billing_period", type: "select", options: ["month", "quarter", "year"] }, { name: "products", type: "json", required: true, hint: "Product IDs, e.g. [3, 17]" }, { name: "description", type: "textarea" }, { name: "is_active", type: "checkbox" }, { name: "is_public", type: "checkbox" }]} /> },
    { value: "promotions", label: "Promotions", render: () => <ResourcePage title="Promotions" endpoint="/catalog/promotions/" canCreate={m} canEdit={m} canDelete={m}
      columns={[{ key: "code", label: "Code", render: (p: any) => <span className="font-mono">{p.code}</span> }, { key: "name", label: "Name" }, { key: "discount_type", label: "Type" }, { key: "value", label: "Value" }, { key: "redemptions", label: "Used" }, { key: "ends_at", label: "Ends", render: (p: any) => date(p.ends_at) }]}
      fields={[{ name: "code", required: true }, { name: "name", required: true }, { name: "discount_type", type: "select", required: true, options: ["percent", "fixed", "extra_days", "free_upgrade"] }, { name: "value", type: "number", required: true },
        { name: "starts_at", type: "datetime-local", required: true }, { name: "ends_at", type: "datetime-local", required: true }, { name: "max_redemptions", type: "number" }, { name: "per_customer_limit", type: "number" }, { name: "new_customers_only", type: "checkbox" },
        { name: "products", type: "json", hint: "Product IDs (empty = all)" }, { name: "is_active", type: "checkbox" }, { name: "description", type: "textarea" }]} /> },
  ]} />;
}
