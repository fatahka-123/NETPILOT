"use client";
import { Award, Clock, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Button, Card, Empty, Input, Loading, Select } from "@/components/ui";
import { download } from "@/lib/api";
import { kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function CourseCard({ c }: { c: any }) {
  return (
    <Link href={`/learn/courses/${c.slug}`} className="card block overflow-hidden hover:shadow-lg">
      <div className="flex h-32 items-center justify-center bg-gradient-to-br from-navy-700 to-electric-500 text-white">{c.thumbnail ? <img src={c.thumbnail} alt="" className="h-full w-full object-cover" /> : <span className="px-4 text-center font-semibold">{c.title}</span>}</div>
      <div className="p-4">
        <div className="flex flex-wrap gap-1"><Badge tone="blue">{c.level}</Badge><Badge>{c.access === "free" ? "Free" : c.access === "premium" ? kes(c.price) : c.access}</Badge>{c.language === "sw" && <Badge>Kiswahili</Badge>}</div>
        <p className="mt-2 font-semibold">{c.title}</p><p className="line-clamp-2 text-sm text-slate-500">{c.subtitle}</p>
        <p className="mt-2 flex items-center gap-3 text-xs text-slate-500"><span>{c.instructor_name}</span><span className="flex items-center gap-1"><Clock className="h-3 w-3" />{c.estimated_hours}h · {c.lesson_count} lessons</span></p>
        {c.sponsor && <p className="mt-1 text-xs text-emerald-600">Sponsored by {c.sponsor}</p>}
      </div>
    </Link>
  );
}

function Catalog() {
  const sp = useSearchParams();
  const [q, setQ] = useState(sp.get("q") || ""); const [level, setLevel] = useState(""); const [access, setAccess] = useState(""); const [cat, setCat] = useState("");
  const cats = useApi<any>("/academy/categories/");
  const { data, loading } = useApi<any>(`/academy/courses/?status=published&search=${encodeURIComponent(q)}&level=${level}&access=${access}&category=${cat}`);
  const rec = useApi<any[]>("/academy/courses/recommended/");
  return (
    <div className="space-y-6">
      {rec.data && rec.data.length > 0 && !q && <div><h2 className="mb-3 font-semibold">Recommended for you</h2><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{rec.data.slice(0, 4).map((c) => <CourseCard key={c.id} c={c} />)}</div></div>}
      <div className="flex flex-wrap gap-2">
        <div className="relative min-w-[220px] flex-1"><Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><Input className="pl-9" placeholder="Search courses…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search courses" /></div>
        <Select value={cat} onChange={(e) => setCat(e.target.value)} placeholder="All categories" options={(cats.data?.results ?? []).map((c: any) => ({ value: c.id, label: c.name }))} />
        <Select value={level} onChange={(e) => setLevel(e.target.value)} placeholder="Any level" options={["beginner", "intermediate", "advanced"]} />
        <Select value={access} onChange={(e) => setAccess(e.target.value)} placeholder="Any price" options={["free", "premium", "subscription", "sponsored"]} />
      </div>
      {loading ? <Loading /> : data?.results?.length ? <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{data.results.map((c: any) => <CourseCard key={c.id} c={c} />)}</div> : <Empty title="No courses match" />}
    </div>
  );
}

function Mine() {
  const { data, loading } = useApi<any[]>("/academy/courses/my_learning/");
  if (loading) return <Loading />;
  if (!data?.length) return <Empty title="You haven't started a course yet" action={<Button href="/learn">Browse courses</Button>} />;
  return <div className="grid gap-4 md:grid-cols-2">{data.map((e) => (
    <Card key={e.id} title={e.course_title} subtitle={e.is_saved_only ? "Saved for later" : e.status.replace("_", " ")}>
      <div className="h-2 rounded-full bg-slate-200 dark:bg-white/10"><div className="h-2 rounded-full bg-electric-500" style={{ width: `${e.progress_percent}%` }} /></div>
      <p className="mt-1 text-sm text-slate-500">{e.progress_percent}% complete</p>
      <div className="mt-3 flex gap-2"><Button size="sm" href={`/learn/courses/${e.course_slug || ""}`} disabled={!e.course_slug}>Continue</Button>
        {e.certificate && !e.certificate.is_revoked && <Button size="sm" variant="outline" onClick={() => download(`/academy/certificates/${e.certificate.id}/pdf/`, `certificate-${e.certificate.number}.pdf`)}><Award className="h-4 w-4" />Certificate</Button>}</div>
      {e.certificate && <p className="mt-2 text-xs text-slate-500">Verify at netpilot.co.ke/verify/{e.certificate.verification_code}</p>}
    </Card>))}</div>;
}

export default function Learn() {
  return <TabbedPage title="NetPilot Academy" subtitle="Digital skills, networking, business and more — learn on your phone, earn verifiable certificates." tabs={[
    { value: "catalog", label: "Browse", render: () => <Catalog /> }, { value: "mine", label: "My learning", render: () => <Mine /> }]} />;
}
