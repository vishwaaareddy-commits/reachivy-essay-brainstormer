"use client";
import { useState } from "react";
import { ArrowRight, Compass, Mic, ListChecks, Loader2 } from "lucide-react";
import { api, SessionData } from "@/lib/api";
import { Err } from "./Shell";

export const DEFAULT_PROMPT =
  "How has your life experience contributed to your personal story—your character, values, perspectives, or skills—and what you want to pursue at (this college)?";

export function Welcome({ onStart, resume, onResume, onDiscard }: { onStart: () => void; resume?: SessionData | null; onResume?: () => void; onDiscard?: () => void }) {
  const items = [
    { i: Mic, t: "Talk it through", d: "A real-time voice conversation that follows your lead." },
    { i: Compass, t: "Find your story", d: "Questions that surface your experiences, values and goals." },
    { i: ListChecks, t: "Leave with a plan", d: "A strategy and a word-by-word structure for your essay." },
  ];
  return (
    <section className="mx-auto max-w-5xl px-5 pb-20 pt-16 md:pt-24">
      <p className="mb-5 text-xs font-semibold uppercase tracking-[0.2em] text-clay">College essay brainstorming</p>
      <h1 className="max-w-3xl font-serif text-5xl font-medium leading-[1.05] md:text-6xl">
        Your story is already there. Let&rsquo;s find it.
      </h1>
      <p className="mt-6 max-w-xl text-lg leading-relaxed text-muted">
        ReachIvy listens to you talk about your life, asks the follow-up questions a great counselor would, and turns what you share into a clear essay plan. It never writes your essay or invents details for you.
      </p>
      <button onClick={onStart} className="btn-primary mt-9 !px-7 !py-4 text-base">Start brainstorming <ArrowRight size={18} /></button>
      {resume && (
        <div className="card mt-6 flex max-w-xl flex-wrap items-center justify-between gap-3 p-4 text-sm">
          <span>Saved session for <b>{resume.college}</b></span>
          <span className="flex gap-2"><button onClick={onResume} className="btn-ghost !py-2">Resume</button><button onClick={onDiscard} className="btn-ghost !py-2">Delete</button></span>
        </div>
      )}
      <div className="mt-16 grid gap-4 md:grid-cols-3">
        {items.map(({ i: I, t, d }) => (
          <div key={t} className="card p-6">
            <span className="mb-4 grid h-10 w-10 place-items-center rounded-xl bg-pine-soft text-pine"><I size={19} /></span>
            <h3 className="font-serif text-lg font-semibold">{t}</h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted">{d}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

export function InfoForm({ onCreated }: { onCreated: (s: SessionData) => void }) {
  const [name, setName] = useState("");
  const [college, setCollege] = useState("");
  const [prompt, setPrompt] = useState(DEFAULT_PROMPT);
  const [limit, setLimit] = useState(350);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const finalPrompt = prompt.replace("(this college)", college.trim());
      onCreated(await api<SessionData>("/api/sessions", "POST", { student_name: name, college, prompt: finalPrompt, word_limit: limit }));
    } catch (e: any) { setErr(e.message); setBusy(false); }
  }

  return (
    <section className="mx-auto max-w-2xl px-5 py-14">
      <h2 className="font-serif text-3xl font-medium">Tell us a little first</h2>
      <p className="mt-2 text-muted">This sets up your coach. Only what you enter here and in the conversation is stored, and you can delete it any time.</p>
      <form onSubmit={submit} className="card mt-8 space-y-5 p-6 md:p-8">
        <div>
          <label className="label">Your name <span className="font-normal normal-case tracking-normal">(optional)</span></label>
          <input className="field" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="First name is fine" />
        </div>
        <div>
          <label className="label">College</label>
          <input className="field" required value={college} onChange={(e) => setCollege(e.target.value)} maxLength={200} placeholder="e.g. Brown University" />
        </div>
        <div>
          <label className="label">Essay prompt</label>
          <textarea className="field min-h-[110px]" required value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={1500} />
          <p className="mt-1.5 text-xs text-muted">&ldquo;(this college)&rdquo; is replaced with your college.</p>
        </div>
        <div>
          <label className="label">Word limit</label>
          <input type="number" className="field !w-32" min={50} max={1000} value={limit} onChange={(e) => setLimit(Number(e.target.value) || 350)} />
        </div>
        <Err msg={err} />
        <button className="btn-primary w-full" disabled={busy || !college.trim()}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <>Continue <ArrowRight size={16} /></>}
        </button>
      </form>
    </section>
  );
}
