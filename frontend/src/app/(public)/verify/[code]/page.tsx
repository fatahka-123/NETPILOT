"use client";
import { BadgeCheck, XCircle } from "lucide-react";
import { useParams } from "next/navigation";
import { Card, Loading } from "@/components/ui";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/** Public verification of NetPilot Academy certificates (QR / link printed on each certificate). */
export default function Verify() {
  const { code } = useParams<{ code: string }>();
  const { data, error, loading } = useApi<any>(`/academy/verify/${encodeURIComponent(code)}/`);
  return (
    <section className="mx-auto max-w-lg px-4 py-16">
      {loading ? <Loading /> : data?.valid ? (
        <Card><div className="text-center"><BadgeCheck className="mx-auto h-14 w-14 text-emerald-500" /><h1 className="mt-3 text-2xl font-bold">Certificate verified</h1>
          <p className="mt-4 text-lg font-semibold">{data.student}</p><p className="text-slate-500">completed</p><p className="text-lg font-semibold">{data.course}</p>
          <p className="mt-4 text-sm text-slate-500">Certificate {data.number} · issued {dt(data.issued_at)}</p></div></Card>
      ) : (
        <Card><div className="text-center"><XCircle className="mx-auto h-14 w-14 text-red-500" /><h1 className="mt-3 text-2xl font-bold">{data && !data.valid && !error ? "Certificate revoked" : "Certificate not found"}</h1>
          <p className="mt-2 text-sm text-slate-500">Check the code and try again, or contact academy@netpilot.co.ke.</p></div></Card>
      )}
    </section>
  );
}
