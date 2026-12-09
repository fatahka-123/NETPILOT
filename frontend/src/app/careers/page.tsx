"use client";
import { ask } from "@/components/Dialogs";
import { BadgeCheck, Bookmark, Flag, MapPin, Search, ShieldAlert } from "lucide-react";
import { useState } from "react";
import AssistantChat from "@/components/AssistantChat";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Badge, Button, Card, Empty, Field, Input, Loading, Modal, Select, Stat, Textarea, useToast, ErrorState } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const TYPES = [{ value: "full_time", label: "Full-time" }, { value: "part_time", label: "Part-time" }, { value: "contract", label: "Contract" }, { value: "internship", label: "Internship" }, { value: "freelance", label: "Freelance" }, { value: "local_business", label: "Local business" }];

function JobDetail({ job, close }: { job: any; close: () => void }) {
  const toast = useToast();
  const gap = useApi<any>(`/careers/jobs/${job.id}/skills_gap/`);
  const [cover, setCover] = useState("");
  const [rate, setRate] = useState("");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2"><Badge tone="blue">{job.job_type.replace("_", " ")}</Badge>{job.is_remote && <Badge tone="green">Remote</Badge>}{job.employer_verified ? <Badge tone="green">Verified employer</Badge> : <Badge tone="amber">Unverified employer</Badge>}</div>
      {job.fraud_score >= 40 && <Alert tone="warning"><ShieldAlert className="mr-1 inline h-4 w-4" />Be careful: never pay to apply for a job. Report suspicious listings.</Alert>}
      <p className="text-sm text-slate-500">{job.employer_name} · {job.location} · {job.salary_min ? `${kes(job.salary_min)} – ${kes(job.salary_max)}` : job.budget ? `Budget ${kes(job.budget)}` : "Salary not stated"}{job.application_deadline && ` · apply by ${job.application_deadline}`}</p>
      <div className="whitespace-pre-line text-sm">{job.description}</div>
      {job.requirements && <><h4 className="font-semibold">Requirements</h4><p className="whitespace-pre-line text-sm">{job.requirements}</p></>}
      {gap.data && <Card title={`Your skills match${gap.data.match_percent != null ? ` — ${gap.data.match_percent}%` : ""}`}><p className="text-sm">Matched: {gap.data.matched.join(", ") || "—"}</p><p className="text-sm">Missing: {gap.data.missing.join(", ") || "None"}</p><p className="mt-1 text-sm text-slate-500">{gap.data.suggestion} {gap.data.missing.length > 0 && <a className="link" href={`/learn?q=${encodeURIComponent(gap.data.missing[0])}`}>Browse Academy</a>}</p></Card>}
      <form className="space-y-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/careers/applications/", { job: job.id, cover_letter: cover, proposed_rate: rate || null }); toast("Application sent"); close(); } catch (x: any) { toast(x.message, "error"); } }}>
        <Field label="Cover letter"><Textarea rows={5} value={cover} onChange={(e) => setCover(e.target.value)} required /></Field>
        {job.job_type === "freelance" && <Field label="Your rate (KES)"><Input type="number" value={rate} onChange={(e) => setRate(e.target.value)} /></Field>}
        <div className="flex gap-2"><Button type="submit">Apply (uses your profile CV)</Button><Button type="button" variant="outline" onClick={() => post(`/careers/jobs/${job.id}/save/`).then(() => toast("Saved"))}><Bookmark className="h-4 w-4" />Save</Button>
          <Button type="button" variant="ghost" onClick={async () => { const d = await ask("What's wrong with this listing?", { multiline: true, okLabel: "Report" }); if (d) { await post(`/careers/jobs/${job.id}/report/`, { reason: "fraud", details: d }); toast("Reported — thank you"); } }}><Flag className="h-4 w-4" />Report</Button></div>
      </form>
    </div>
  );
}

function Jobs() {
  const [q, setQ] = useState(""); const [type, setType] = useState(""); const [remote, setRemote] = useState(""); const [verified, setVerified] = useState(false);
  const { data, loading } = useApi<any>(`/careers/jobs/?search=${encodeURIComponent(q)}&job_type=${type}&is_remote=${remote}&verified_only=${verified}`);
  const rec = useApi<any[]>("/careers/jobs/recommended/");
  const [open, setOpen] = useState<any>(null);
  const card = (j: any) => (
    <button key={j.id} onClick={() => setOpen(j)} className="card block w-full p-4 text-left hover:shadow-lg">
      <p className="font-semibold">{j.title}</p><p className="flex items-center gap-1 text-sm text-slate-500">{j.employer_name}{j.employer_verified && <BadgeCheck className="h-4 w-4 text-electric-500" />}</p>
      <p className="mt-1 flex items-center gap-1 text-xs text-slate-500"><MapPin className="h-3 w-3" />{j.location}{j.is_remote && " · Remote"} · {j.job_type.replace("_", " ")} · {dt(j.created_at)}</p>
    </button>);
  return (
    <div className="space-y-6">
      {rec.data && rec.data.length > 0 && !q && <div><h2 className="mb-2 font-semibold">Recommended for you</h2><div className="grid gap-3 md:grid-cols-3">{rec.data.slice(0, 3).map(card)}</div></div>}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1"><Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><Input className="pl-9" placeholder="Job title, skill or location" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search jobs" /></div>
        <Select value={type} onChange={(e) => setType(e.target.value)} placeholder="All types" options={TYPES} />
        <Select value={remote} onChange={(e) => setRemote(e.target.value)} placeholder="On-site or remote" options={[{ value: "true", label: "Remote" }, { value: "false", label: "On-site" }]} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} />Verified employers only</label>
      </div>
      {loading ? <Loading /> : data?.results?.length ? <div className="grid gap-3 md:grid-cols-2">{data.results.map(card)}</div> : <Empty title="No jobs match" />}
      <Modal open={!!open} onClose={() => setOpen(null)} title={open?.title || ""} wide>{open && <JobDetail job={open} close={() => setOpen(null)} />}</Modal>
    </div>
  );
}

function Profile() {
  const toast = useToast();
  const { data, loading, reload, error } = useApi<any>("/careers/profiles/me/");
  const [f, setF] = useState<any>(null);
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (loading || !data) return <Loading />;
  const v = f ?? { ...data, skills: (data.skills || []).join(", ") };
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="lg:col-span-2" title="Your career profile" subtitle="Employers see this when you apply. Public profiles appear in freelancer search.">
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); try { await patch("/careers/profiles/me/", { ...v, cv: undefined, skills: String(v.skills).split(",").map((s: string) => s.trim()).filter(Boolean) }); toast("Saved"); setF(null); reload(); } catch (x: any) { toast(x.message, "error"); } }}>
          <Field label="Headline" className="sm:col-span-2"><Input value={v.headline || ""} onChange={(e) => setF({ ...v, headline: e.target.value })} /></Field>
          <Field label="Summary" className="sm:col-span-2"><Textarea rows={4} value={v.summary || ""} onChange={(e) => setF({ ...v, summary: e.target.value })} /></Field>
          <Field label="Skills (comma separated)" className="sm:col-span-2"><Input value={v.skills} onChange={(e) => setF({ ...v, skills: e.target.value })} /></Field>
          <Field label="Years of experience"><Input type="number" value={v.experience_years ?? ""} onChange={(e) => setF({ ...v, experience_years: e.target.value })} /></Field>
          <Field label="Location"><Input value={v.location || ""} onChange={(e) => setF({ ...v, location: e.target.value })} /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!v.is_freelancer} onChange={(e) => setF({ ...v, is_freelancer: e.target.checked })} />Available for freelance work</label>
          <Field label="Hourly rate (KES)"><Input type="number" value={v.hourly_rate ?? ""} onChange={(e) => setF({ ...v, hourly_rate: e.target.value || null })} /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!v.is_public} onChange={(e) => setF({ ...v, is_public: e.target.checked })} />Public profile</label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!v.academy_certificates_visible} onChange={(e) => setF({ ...v, academy_certificates_visible: e.target.checked })} />Show my Academy certificates</label>
          <Button type="submit">Save profile</Button>
        </form>
      </Card>
      <Card title="AI career assistant"><AssistantChat assistant="career" compact intro="Paste your CV summary for feedback, a job description to analyse, or ask for interview practice." /></Card>
    </div>
  );
}

function Employer() {
  const toast = useToast();
  const a = useApi<any>("/careers/employers/analytics/");
  const [f, setF] = useState<any>({});
  if (a.loading) return <Loading />;
  if (a.error) return (
    <Card title="Hire on NetPilot Careers" subtitle="Employers are verified to protect job seekers. Listings are screened for fraud signals." className="max-w-2xl">
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/careers/employers/", f); toast("Employer profile created — pending verification"); a.reload(); } catch (x: any) { toast(x.message, "error"); } }}>
        <Field label="Company name"><Input value={f.company_name || ""} onChange={(e) => setF({ ...f, company_name: e.target.value })} required /></Field>
        <Field label="Industry"><Input value={f.industry || ""} onChange={(e) => setF({ ...f, industry: e.target.value })} /></Field>
        <Field label="Location"><Input value={f.location || ""} onChange={(e) => setF({ ...f, location: e.target.value })} /></Field>
        <Field label="Website"><Input value={f.website || ""} onChange={(e) => setF({ ...f, website: e.target.value })} /></Field>
        <Field label="Registration no."><Input value={f.registration_number || ""} onChange={(e) => setF({ ...f, registration_number: e.target.value })} /></Field>
        <Field label="KRA PIN"><Input value={f.kra_pin || ""} onChange={(e) => setF({ ...f, kra_pin: e.target.value })} /></Field>
        <Field label="About" className="sm:col-span-2"><Textarea value={f.description || ""} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
        <Button type="submit">Create employer profile</Button>
      </form>
    </Card>);
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-4"><Stat label="Jobs" value={a.data.jobs} hint={`${a.data.published} published`} /><Stat label="Applications" value={a.data.applications} /><Stat label="Views" value={a.data.views} /><Stat label="Shortlisted" value={a.data.by_status.find((s: any) => s.status === "shortlisted")?.n ?? 0} tone="green" /></div>
      <ResourcePage title="My job listings" endpoint="/careers/jobs/?mine=1" createEndpoint="/careers/jobs/" canCreate canEdit
        columns={[{ key: "title", label: "Job" }, { key: "job_type", label: "Type" }, statusCol(), { key: "application_count", label: "Applicants" }, { key: "views", label: "Views" }, dateCol("created_at", "Posted")]}
        fields={[{ name: "title", required: true }, { name: "job_type", type: "select", options: TYPES }, { name: "location", required: true }, { name: "is_remote", type: "checkbox" }, { name: "description", type: "textarea", required: true }, { name: "requirements", type: "textarea" }, { name: "skills", type: "json", hint: '["Python", "Networking"]' }, { name: "salary_min", type: "number" }, { name: "salary_max", type: "number" }, { name: "budget", type: "number" }, { name: "application_deadline", type: "date" }]} defaults={{ job_type: "full_time", skills: [] }} />
      <ResourcePage title="Applicants" endpoint="/careers/applications/?as_employer=1" filters={[{ name: "status", label: "Status", options: ["submitted", "reviewed", "shortlisted", "interview", "offered", "hired", "rejected"] }]}
        columns={[{ key: "job_title", label: "Job" }, { key: "applicant_name", label: "Applicant" }, { key: "cover_letter", label: "Cover letter", render: (r: any) => <span className="line-clamp-2">{r.cover_letter}</span> }, { key: "cv", label: "CV", render: (r: any) => r.cv ? <a className="link" href={r.cv} target="_blank">Open</a> : "—" }, statusCol()]}
        actions={["reviewed", "shortlisted", "interview", "offered", "hired", "rejected"].map((s) => ({ label: s, endpoint: (r: any) => `/careers/applications/${r.id}/set_status/`, body: () => ({ status: s }) }))} />
    </div>
  );
}

export default function Careers() {
  const { user } = useAuth();
  return <TabbedPage title="NetPilot Careers" subtitle="Jobs, internships and freelance work — with verified employers and scam protection" tabs={[
    { value: "jobs", label: "Find jobs", render: () => <Jobs /> },
    { value: "applications", label: "My applications", render: () => <ResourcePage title="My applications" endpoint={`/careers/applications/?applicant=${user?.id ?? ""}`} columns={[{ key: "job_title", label: "Job" }, statusCol(), dateCol("created_at", "Applied")]} actions={[{ label: "Withdraw", endpoint: (a: any) => `/careers/applications/${a.id}/withdraw/`, show: (a: any) => !["hired", "rejected", "withdrawn"].includes(a.status), confirm: "Withdraw this application?" }]} /> },
    { value: "profile", label: "Profile & AI coach", render: () => <Profile /> },
    { value: "freelance", label: "Freelance services", render: () => <ResourcePage title="Freelance services" endpoint="/careers/freelance-services/" canCreate columns={[{ key: "title", label: "Service" }, { key: "category", label: "Category" }, { key: "starting_price", label: "From", render: (s: any) => kes(s.starting_price) }, { key: "delivery_days", label: "Days" }]}
      fields={[{ name: "title", required: true }, { name: "category", required: true }, { name: "description", type: "textarea", required: true }, { name: "starting_price", type: "number", required: true }, { name: "delivery_days", type: "number" }, { name: "portfolio_links", type: "json" }]} defaults={{ delivery_days: 7, portfolio_links: [] }}
      actions={[{ label: "Hire / enquire", endpoint: () => "/careers/client-inquiries/", prompt: { field: "message", label: "Describe your project" }, body: (s: any) => ({ service: s.id }), show: (s: any) => s.freelancer !== user?.id }]} /> },
    { value: "alerts", label: "Job alerts", render: () => <ResourcePage title="Job alerts" subtitle="We'll notify you by SMS/email when matching jobs are posted." endpoint="/careers/alerts/" canCreate canDelete columns={[{ key: "keywords", label: "Keywords" }, { key: "job_type", label: "Type" }, { key: "location", label: "Location" }]} fields={[{ name: "keywords", required: true }, { name: "job_type", type: "select", options: TYPES }, { name: "location" }, { name: "is_active", type: "checkbox" }]} defaults={{ is_active: true }} /> },
    { value: "employer", label: "For employers", render: () => <Employer /> },
  ]} />;
}
