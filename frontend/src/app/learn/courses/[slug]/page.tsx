"use client";
import { Bot, CheckCircle2, FileDown, Lock, PlayCircle, Video } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import AssistantChat from "@/components/AssistantChat";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Badge, Button, Card, Field, Input, Loading, Modal, PageHeader, Textarea, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Quiz({ quiz, onDone }: { quiz: any; onDone: () => void }) {
  const [ans, setAns] = useState<Record<string, number>>({});
  const [res, setRes] = useState<any>(null);
  const toast = useToast();
  return (
    <div className="space-y-4">
      {quiz.questions.map((q: any, i: number) => {
        const fb = res?.feedback.find((f: any) => f.question === q.id);
        return <div key={q.id} className={`rounded-xl border p-3 ${fb ? (fb.correct ? "border-emerald-400" : "border-red-400") : "border-slate-200 dark:border-white/10"}`}>
          <p className="font-medium">{i + 1}. {q.text}</p>
          {q.options.map((o: string, k: number) => <label key={k} className="mt-1 flex items-center gap-2 text-sm"><input type="radio" name={`q${q.id}`} checked={ans[q.id] === k} onChange={() => setAns({ ...ans, [q.id]: k })} disabled={!!res} />{o}</label>)}
          {fb && fb.explanation && <p className="mt-2 text-xs text-slate-500">{fb.explanation}</p>}
        </div>;
      })}
      {res ? <Alert tone={res.attempt.passed ? "success" : "warning"}>Score {res.attempt.score_percent}% — {res.attempt.passed ? "passed" : `pass mark is ${quiz.pass_percent}%`}.<Button size="sm" variant="outline" className="ml-3" onClick={() => { setRes(null); setAns({}); }}>Try again</Button></Alert>
        : <Button onClick={async () => { try { setRes(await post(`/academy/quizzes/${quiz.id}/attempt/`, { answers: ans })); onDone(); } catch (e: any) { toast(e.message, "error"); } }} disabled={Object.keys(ans).length < quiz.questions.length}>Submit answers</Button>}
    </div>
  );
}

export default function Course() {
  const { slug } = useParams<{ slug: string }>();
  const toast = useToast();
  const { data: c, loading, reload, error } = useApi<any>(`/academy/courses/${slug}/`);
  const lessons = useApi<any>(c ? `/academy/lessons/?course=${c.id}&page_size=200` : null);
  const quizzes = useApi<any>(c ? `/academy/quizzes/?course=${c.id}` : null);
  const assignments = useApi<any>(c ? `/academy/assignments/?course=${c.id}` : null);
  const enr = useApi<any>(c ? `/academy/enrollments/?course=${c.id}` : null);
  const live = useApi<any>(c ? `/academy/live-classes/?course=${c.id}` : null);
  const threads = useApi<any>(c ? `/academy/threads/?course=${c.id}` : null);
  const [lesson, setLesson] = useState<any>(null);
  const [quiz, setQuiz] = useState<any>(null);
  const [pay, setPay] = useState(false);
  const [license, setLicense] = useState("");
  const [tutor, setTutor] = useState(false);
  const [thread, setThread] = useState({ title: "", body: "" });
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (loading || !c) return <Loading />;
  const enrollment = enr.data?.results?.[0];
  const active = enrollment && ["active", "completed"].includes(enrollment.status);
  const enrol = async () => {
    try {
      if (license) { await post(`/academy/courses/${slug}/enroll/`, { license_code: license }); reload(); enr.reload(); lessons.reload(); return; }
      if (c.access === "premium") { setPay(true); return; }
      await post(`/academy/courses/${slug}/enroll/`, {}); toast("Enrolled"); enr.reload(); lessons.reload();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const ls = lessons.data?.results ?? [];
  const modules = ls.reduce((m: Record<string, any[]>, l: any) => { (m[l.module_title || "Lessons"] ||= []).push(l); return m; }, {});
  return (
    <div>
      <PageHeader back="/learn" title={c.title} subtitle={`${c.instructor_name} · ${c.level} · ${c.estimated_hours}h · ${c.language === "sw" ? "Kiswahili" : "English"}`}
        actions={active ? <Button variant="outline" onClick={() => setTutor(true)}><Bot className="h-4 w-4" />AI tutor</Button> : <Button onClick={enrol}>{c.access === "premium" ? `Enrol — ${kes(c.price)}` : "Enrol free"}</Button>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {lesson ? (
            <Card title={lesson.title} action={<Button size="sm" variant="ghost" onClick={() => setLesson(null)}>Close</Button>}>
              {lesson.locked ? <Alert tone="info"><Lock className="mr-1 inline h-4 w-4" />Enrol to unlock this lesson.</Alert> : <>
                {lesson.video_file && <video controls className="w-full rounded-xl" src={lesson.video_file} />}
                {lesson.video_url && <a className="link flex items-center gap-1" href={lesson.video_url} target="_blank"><Video className="h-4 w-4" />Watch video</a>}
                {lesson.content && <div className="prose prose-sm mt-3 max-w-none whitespace-pre-line dark:prose-invert">{lesson.content}</div>}
                {lesson.material && <a className="link mt-3 flex items-center gap-1" href={lesson.material} target="_blank"><FileDown className="h-4 w-4" />Download material</a>}
                {active && <Button className="mt-4" onClick={async () => { await post(`/academy/lessons/${lesson.id}/complete/`); toast("Lesson complete"); enr.reload(); }}><CheckCircle2 className="h-4 w-4" />Mark complete</Button>}</>}
            </Card>
          ) : (
            <Card title="About this course"><p className="whitespace-pre-line text-sm">{c.description}</p>
              {c.learning_outcomes?.length > 0 && <><h4 className="mt-4 font-semibold">You will learn</h4><ul className="mt-1 list-disc pl-5 text-sm">{c.learning_outcomes.map((o: string) => <li key={o}>{o}</li>)}</ul></>}
              {c.prerequisites?.length > 0 && <p className="mt-3 text-sm text-slate-500">Prerequisites: {c.prerequisites.join(", ")}</p>}
              {c.license_note && <p className="mt-3 text-xs text-slate-500">{c.license_note}</p>}</Card>
          )}
          {Object.entries(modules).map(([m, items]) => (
            <Card key={m} title={m}><ul className="divide-y divide-slate-100 dark:divide-white/5">{(items as any[]).map((l) => (
              <li key={l.id}><button className="flex w-full items-center justify-between py-2 text-left text-sm" onClick={() => setLesson(l)}>
                <span className="flex items-center gap-2">{l.locked ? <Lock className="h-4 w-4 text-slate-400" /> : <PlayCircle className="h-4 w-4 text-electric-500" />}{l.title}{l.is_preview && <Badge tone="green">Preview</Badge>}</span><span className="text-xs text-slate-500">{l.duration_minutes} min</span></button></li>))}</ul></Card>))}
          {active && (quizzes.data?.results ?? []).length > 0 && <Card title="Quizzes & assessments"><ul className="space-y-2">{quizzes.data.results.map((q: any) => <li key={q.id} className="flex items-center justify-between text-sm"><span>{q.title}{q.is_final_assessment && <Badge tone="amber" className="ml-2">Final</Badge>}</span><Button size="sm" variant="outline" onClick={() => setQuiz(q)}>Start</Button></li>)}</ul></Card>}
          {active && (assignments.data?.results ?? []).map((a: any) => <AssignmentCard key={a.id} a={a} />)}
          {active && <Card title="Discussion">
            <ul className="mb-3 space-y-2">{(threads.data?.results ?? []).map((t: any) => <li key={t.id} className="rounded-xl bg-slate-50 p-3 text-sm dark:bg-white/5"><p className="font-medium">{t.title}</p><p className="text-slate-500">{t.body}</p></li>)}</ul>
            <form className="space-y-2" onSubmit={async (e) => { e.preventDefault(); await post("/academy/threads/", { ...thread, course: c.id }); setThread({ title: "", body: "" }); threads.reload(); }}>
              <Input placeholder="Question title" value={thread.title} onChange={(e) => setThread({ ...thread, title: e.target.value })} required /><Textarea placeholder="Details" value={thread.body} onChange={(e) => setThread({ ...thread, body: e.target.value })} required /><Button size="sm" type="submit">Post</Button></form>
          </Card>}
        </div>
        <div className="space-y-6">
          {enrollment && <Card title="Your progress"><div className="h-2 rounded-full bg-slate-200 dark:bg-white/10"><div className="h-2 rounded-full bg-electric-500" style={{ width: `${enrollment.progress_percent}%` }} /></div><p className="mt-1 text-sm">{enrollment.progress_percent}% · {enrollment.status.replace("_", " ")}</p>
            {enrollment.certificate && <p className="mt-2 text-sm text-emerald-600">Certificate {enrollment.certificate.number} issued.</p>}</Card>}
          {!active && <Card title="Have a licence code?" subtitle="From your school, employer or sponsor"><div className="flex gap-2"><Input value={license} onChange={(e) => setLicense(e.target.value)} aria-label="Licence code" /><Button onClick={enrol} disabled={!license}>Apply</Button></div></Card>}
          {(live.data?.results ?? []).length > 0 && <Card title="Live classes"><ul className="space-y-2 text-sm">{live.data.results.map((l: any) => <li key={l.id}><p className="font-medium">{l.title}</p><p className="text-slate-500">{dt(l.starts_at)} · {l.duration_minutes} min</p>{active && (l.join_url || l.recording_url) && <a className="link" href={l.recording_url || l.join_url} target="_blank">{l.recording_url ? "Watch recording" : "Join"}</a>}</li>)}</ul></Card>}
          <Card title="Certificate">{c.certificate_enabled ? <p className="text-sm">Complete all lessons and score at least {c.pass_mark_percent}% on the final assessment to earn a verifiable certificate.</p> : <p className="text-sm text-slate-500">This course does not award a certificate.</p>}</Card>
        </div>
      </div>
      <Modal open={pay} onClose={() => setPay(false)} title={`Enrol in ${c.title}`}>
        <PaymentFlow amount={c.price} start={async (phone) => (await post(`/academy/courses/${slug}/enroll/`, { phone })).payment} onDone={() => { setPay(false); enr.reload(); lessons.reload(); }} />
      </Modal>
      <Modal open={!!quiz} onClose={() => setQuiz(null)} title={quiz?.title || "Quiz"} wide>{quiz && <Quiz quiz={quiz} onDone={() => enr.reload()} />}</Modal>
      <Modal open={tutor} onClose={() => setTutor(false)} title="AI tutor" wide><AssistantChat assistant="learning" contextPrefix={`[Course: ${c.title}] `} intro="Ask me to explain a concept from this course, quiz you, or suggest what to study next." /></Modal>
    </div>
  );
}

function AssignmentCard({ a }: { a: any }) {
  const toast = useToast();
  const { user } = useAuth();
  const subs = useApi<any>(user ? `/academy/submissions/?assignment=${a.id}&student=${user.id}` : null);
  const [text, setText] = useState("");
  const mine = subs.data?.results?.[0];
  return (
    <Card title={`Assignment: ${a.title}`} subtitle={`Max score ${a.max_score}`}>
      <p className="whitespace-pre-line text-sm">{a.instructions}</p>
      {mine ? <Alert tone={mine.score != null ? "success" : "info"} className="mt-3">{mine.score != null ? `Graded: ${mine.score}/${a.max_score}. ${mine.feedback}` : "Submitted — awaiting grading."}</Alert>
        : <form className="mt-3 space-y-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/academy/submissions/", { assignment: a.id, text }); subs.reload(); } catch (x: any) { toast(x.message, "error"); } }}><Field label="Your answer"><Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} required /></Field><Button size="sm" type="submit">Submit</Button></form>}
    </Card>
  );
}
