"use client";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Button, Empty, Loading, PageHeader } from "@/components/ui";
import { post } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Article() {
  const { slug } = useParams<{ slug: string }>();
  const { data, loading, error } = useApi<any>(`/ai/knowledge/${slug}/`);
  const [voted, setVoted] = useState(false);
  if (loading) return <Loading />;
  if (error || !data) return <div className="mx-auto max-w-3xl px-4 py-16"><Empty title="Article not found" /></div>;
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <PageHeader title={data.title} back="/help" />
      {data.video_url && <a href={data.video_url} className="link mb-4 inline-block">Watch the video tutorial →</a>}
      <div className="whitespace-pre-line leading-relaxed text-slate-700 dark:text-slate-300">{data.content}</div>
      <div className="mt-10 flex items-center gap-3 border-t border-slate-200 pt-6 dark:border-white/10">
        {voted ? <p className="text-sm text-slate-500">Thanks for your feedback.</p> : <>
          <span className="text-sm text-slate-500">Was this helpful?</span>
          <Button size="sm" variant="outline" onClick={async () => { await post(`/ai/knowledge/${slug}/vote/`, { helpful: true }); setVoted(true); }}><ThumbsUp className="h-4 w-4" />Yes</Button>
          <Button size="sm" variant="outline" onClick={async () => { await post(`/ai/knowledge/${slug}/vote/`, { helpful: false }); setVoted(true); }}><ThumbsDown className="h-4 w-4" />No</Button></>}
      </div>
    </div>
  );
}
