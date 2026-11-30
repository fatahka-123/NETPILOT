"use client";
import { Mail, MapPin, Phone } from "lucide-react";
import { useState } from "react";
import { ResourceForm } from "@/components/ResourcePage";
import { Alert, Card } from "@/components/ui";
import { post } from "@/lib/api";

export default function Contact() {
  const [done, setDone] = useState<string>("");
  return (
    <div className="mx-auto grid max-w-6xl gap-10 px-4 py-16 sm:px-6 lg:grid-cols-3">
      <div>
        <h1 className="text-4xl font-bold">Contact us</h1>
        <p className="mt-3 text-slate-500">Sales, installations and general enquiries. Existing customers get the fastest help in the portal.</p>
        <ul className="mt-6 space-y-3 text-sm">
          <li className="flex gap-2"><Phone className="h-4 w-4 text-electric-500" />+254 700 000 000</li>
          <li className="flex gap-2"><Mail className="h-4 w-4 text-electric-500" />hello@netpilot.co.ke</li>
          <li className="flex gap-2"><MapPin className="h-4 w-4 text-electric-500" />Kitengela, Kajiado County</li>
        </ul>
      </div>
      <Card className="lg:col-span-2" title="Send us a message">
        {done ? <Alert tone="success">{done}</Alert> : (
          <ResourceForm submitLabel="Send message" fields={[
            { name: "name", required: true }, { name: "phone", type: "tel", required: true, hint: "e.g. 0712 345 678" },
            { name: "email", type: "email" }, { name: "interest", type: "select", options: ["residential", "business", "institutional", "hotspot_partner", "other"] },
            { name: "address", label: "Location / estate" }, { name: "message", type: "textarea", required: true },
          ]} onSubmit={async (d) => { const r = await post("/coverage/contact/", d); setDone(`${r.detail} Reference ${r.reference}.`); }} />
        )}
      </Card>
    </div>
  );
}
