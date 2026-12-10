"use client";
import { useState } from "react";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Button, Card, Field, Input, Loading, Select, Textarea, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Apply() {
  const toast = useToast();
  const { user } = useAuth();
  const mine = useApi<any>("/academy/instructors/");
  const [f, setF] = useState({ bio: "", expertise: "", payout_phone: "", content_rights_confirmed: false });
  if (mine.loading) return <Loading />;
  const prof = mine.data?.results?.find((p: any) => p.user === user?.id);
  if (prof) return <Alert tone={prof.status === "approved" ? "success" : "info"}>Instructor application: <b>{prof.status}</b>. Revenue share {prof.revenue_share_percent}%.</Alert>;
  return (
    <Card title="Become an instructor" subtitle="Share your skills. Courses are reviewed before publishing; you keep a share of paid enrolments.">
      <form className="max-w-xl space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/academy/instructors/", f); toast("Application submitted"); mine.reload(); } catch (x: any) { toast(x.message, "error"); } }}>
        <Field label="Bio"><Textarea value={f.bio} onChange={(e) => setF({ ...f, bio: e.target.value })} required /></Field>
        <Field label="Expertise"><Input value={f.expertise} onChange={(e) => setF({ ...f, expertise: e.target.value })} required /></Field>
        <Field label="M-Pesa payout number"><Input value={f.payout_phone} onChange={(e) => setF({ ...f, payout_phone: e.target.value })} /></Field>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.content_rights_confirmed} onChange={(e) => setF({ ...f, content_rights_confirmed: e.target.checked })} required />I confirm I own or have licensed all content I upload.</label>
        <Button type="submit">Apply</Button>
      </form>
    </Card>
  );
}

function Analytics() {
  const { user } = useAuth();
  const courses = useApi<any>(user ? `/academy/courses/?instructor=${user.id}` : null);
  const [id, setId] = useState("");
  const slug = courses.data?.results?.find((c: any) => String(c.id) === id)?.slug;
  const a = useApi<any>(slug ? `/academy/courses/${slug}/analytics/` : null);
  return (
    <Card title="Course analytics">
      <Select value={id} onChange={(e) => setId(e.target.value)} placeholder="Choose a course" options={(courses.data?.results ?? []).map((c: any) => ({ value: String(c.id), label: c.title }))} />
      {a.data && <dl className="mt-4 grid gap-3 sm:grid-cols-3">{Object.entries(a.data).map(([k, v]) => <div key={k} className="rounded-xl bg-slate-50 p-3 dark:bg-white/5"><dt className="text-xs text-slate-500">{k.replace(/_/g, " ")}</dt><dd className="font-semibold">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>)}</dl>}
    </Card>
  );
}

export default function Teach() {
  const { user, can } = useAuth();
  const own = user ? `?instructor=${user.id}` : "";
  const courseOpt = { endpoint: `/academy/courses/${own}`, label: "title" };
  return <TabbedPage title="Teach on NetPilot Academy" tabs={[
    { value: "courses", label: "My courses", render: () => can("academy.teach") ? <ResourcePage title="Courses" endpoint={`/academy/courses/${own}`} createEndpoint="/academy/courses/" lookup="slug" canCreate canEdit canDelete
      columns={[{ key: "title", label: "Course" }, statusCol(), { key: "access", label: "Access" }, { key: "price", label: "Price", render: (c: any) => kes(c.price) }, { key: "lesson_count", label: "Lessons" }, { key: "review_notes", label: "Reviewer notes" }]}
      actions={[{ label: "Submit for review", endpoint: (c: any) => `/academy/courses/${c.slug}/submit_for_review/`, show: (c: any) => ["draft", "rejected"].includes(c.status) }, { label: "View", onClick: (c: any) => window.open(`/learn/courses/${c.slug}`, "_blank") }]}
      fields={[{ name: "title", required: true }, { name: "slug" }, { name: "subtitle" }, { name: "description", type: "textarea", required: true }, { name: "category", type: "select", optionsFrom: { endpoint: "/academy/categories/", label: "name" } },
        { name: "level", type: "select", options: ["beginner", "intermediate", "advanced"] }, { name: "language", type: "select", options: ["en", "sw"] }, { name: "access", type: "select", options: ["free", "premium", "subscription", "sponsored"] }, { name: "price", type: "number" }, { name: "sponsor" },
        { name: "estimated_hours", type: "number" }, { name: "learning_outcomes", type: "json" }, { name: "prerequisites", type: "json" }, { name: "certificate_enabled", type: "checkbox" }, { name: "pass_mark_percent", type: "number" }, { name: "license_note" }]}
      defaults={{ level: "beginner", language: "en", access: "free", price: 0, estimated_hours: 2, certificate_enabled: true, pass_mark_percent: 70, learning_outcomes: [], prerequisites: [] }} /> : <Apply /> },
    { value: "lessons", label: "Lessons", render: () => <ResourcePage title="Lessons" endpoint="/academy/lessons/" canCreate canEdit canDelete filters={[{ name: "course", label: "Course", optionsFrom: courseOpt }]}
      columns={[{ key: "order", label: "#" }, { key: "module_title", label: "Module" }, { key: "title", label: "Lesson" }, { key: "lesson_type", label: "Type" }, { key: "duration_minutes", label: "Min" }]}
      fields={[{ name: "course", type: "select", required: true, optionsFrom: courseOpt }, { name: "module_title" }, { name: "title", required: true }, { name: "lesson_type", type: "select", options: ["video", "text", "download", "live"] }, { name: "order", type: "number" }, { name: "video_url" }, { name: "content", type: "textarea" }, { name: "duration_minutes", type: "number" }, { name: "is_preview", type: "checkbox" }]}
      defaults={{ lesson_type: "video", order: 1, duration_minutes: 10 }} /> },
    { value: "quizzes", label: "Quizzes", render: () => <div className="space-y-6">
      <ResourcePage title="Quizzes" endpoint="/academy/quizzes/" canCreate canEdit canDelete columns={[{ key: "title", label: "Quiz" }, { key: "pass_percent", label: "Pass %" }, { key: "is_final_assessment", label: "Final", render: (q: any) => q.is_final_assessment ? "Yes" : "" }, { key: "questions", label: "Questions", render: (q: any) => q.questions?.length ?? 0 }]}
        fields={[{ name: "course", type: "select", required: true, optionsFrom: courseOpt }, { name: "title", required: true }, { name: "pass_percent", type: "number" }, { name: "max_attempts", type: "number" }, { name: "is_final_assessment", type: "checkbox" }, { name: "is_skill_assessment", type: "checkbox" }]} defaults={{ pass_percent: 70, max_attempts: 3 }} />
      <ResourcePage title="Questions" endpoint="/academy/questions/" canCreate canEdit canDelete columns={[{ key: "quiz", label: "Quiz" }, { key: "text", label: "Question" }, { key: "correct_index", label: "Answer #" }]}
        fields={[{ name: "quiz", type: "select", required: true, optionsFrom: { endpoint: "/academy/quizzes/", label: "title" } }, { name: "text", type: "textarea", required: true }, { name: "options", type: "json", hint: 'e.g. ["Option A", "Option B", "Option C"]' }, { name: "correct_index", type: "number", hint: "0-based index of the correct option" }, { name: "explanation", type: "textarea" }, { name: "order", type: "number" }]} defaults={{ options: [], correct_index: 0 }} /></div> },
    { value: "assignments", label: "Assignments", render: () => <div className="space-y-6">
      <ResourcePage title="Assignments" endpoint="/academy/assignments/" canCreate canEdit canDelete columns={[{ key: "title", label: "Title" }, { key: "max_score", label: "Max" }]} fields={[{ name: "course", type: "select", required: true, optionsFrom: courseOpt }, { name: "title", required: true }, { name: "instructions", type: "textarea", required: true }, { name: "max_score", type: "number" }, { name: "due_days_after_enrollment", type: "number" }]} defaults={{ max_score: 100 }} />
      <ResourcePage title="Submissions to grade" endpoint="/academy/submissions/" columns={[{ key: "assignment", label: "Assignment" }, { key: "student", label: "Student" }, { key: "text", label: "Answer", render: (s: any) => <span className="line-clamp-2">{s.text}</span> }, { key: "score", label: "Score" }]}
        actions={[{ label: "Grade", endpoint: (s: any) => `/academy/submissions/${s.id}/grade/`, show: (s: any) => s.score == null, prompt: { field: "score", label: "Score" }, body: () => ({ feedback: "" }) }]} /></div> },
    { value: "live", label: "Live classes", render: () => <ResourcePage title="Live classes" endpoint="/academy/live-classes/" canCreate canEdit canDelete columns={[{ key: "title", label: "Class" }, { key: "starts_at", label: "Starts" }, { key: "provider", label: "Provider" }]} fields={[{ name: "course", type: "select", required: true, optionsFrom: courseOpt }, { name: "title", required: true }, { name: "starts_at", type: "datetime-local", required: true }, { name: "duration_minutes", type: "number" }, { name: "provider" }, { name: "join_url" }, { name: "recording_url" }]} defaults={{ duration_minutes: 60 }} /> },
    { value: "analytics", label: "Analytics", render: () => <Analytics /> },
    { value: "earnings", label: "Earnings", render: () => <ResourcePage title="Earnings" endpoint="/academy/earnings/" columns={[{ key: "enrollment", label: "Enrolment" }, { key: "gross", label: "Gross", render: (e: any) => money(e.gross) }, { key: "share_percent", label: "Share %" }, { key: "amount", label: "You earn", render: (e: any) => money(e.amount) }, { key: "paid", label: "Paid", render: (e: any) => e.paid ? "Yes" : "Pending" }]} /> },
  ]} />;
}
