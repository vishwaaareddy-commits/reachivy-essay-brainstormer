"use client";
import { useState } from "react";
import { ArrowRight, BarChart3, BookOpen, Download, FileText, GraduationCap, Loader2, Mic, Play, PlayCircle, ShieldCheck, User } from "lucide-react";
import { api, Prefs, SessionData } from "@/lib/api";
import { Err, IvyAvatar } from "./Shell";
import { PrefsPicker } from "./PrefsPicker";

export const DEFAULT_PROMPT =
  "How has your life experience contributed to your personal story—your character, values, perspectives, or skills—and what you want to pursue at (this college)?";

const FEATURES = [
  { i: Mic, t: "Smart Interview", d: "Talk or type with Ivy", tone: "bg-brand-soft text-brand" },
  { i: BarChart3, t: "Deep Analysis", d: "Discover your strengths", tone: "bg-gold-soft text-gold-dark" },
  { i: FileText, t: "Personalised Strategy", d: "A clear five-part essay plan", tone: "bg-crimson-soft text-crimson" },
  { i: Download, t: "Professional Report", d: "Download your PDF", tone: "bg-brand-soft text-brand" },
];

/** Stage 1: Ivy's welcome and the details that set up the interview. */
export function DetailsScreen({ onCreated, resume, onResume, onDiscard }: { onCreated: (s: SessionData) => void; resume?: SessionData | null; onResume: () => void; onDiscard: () => void }) {
  const [name, setName] = useState("");
  const [college, setCollege] = useState("");
  const [prompt, setPrompt] = useState(DEFAULT_PROMPT);
  const [limit, setLimit] = useState("350");
  const [prefs, setPrefs] = useState<Prefs>({ language: "en", voice: "marin" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const words = Number(limit);
  const limitOk = Number.isInteger(words) && words >= 50 && words <= 1000;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const finalPrompt = prompt.replace("(this college)", college.trim());
      onCreated(await api<SessionData>("/api/sessions", "POST", { student_name: name, college, prompt: finalPrompt, word_limit: words, ...prefs }));
    } catch (e: any) { setErr(e.message); setBusy(false); }
  }

  return (
    <div className="animate-rise">
      <section className="relative overflow-hidden">
        {/* campus photograph with the 15 Years of Excellence emblem (desktop: right half, fading into the page) */}
        {/* shown at its natural proportions, so the emblem stays crisp; only the outer edges fade into the page */}
        <div className="absolute right-0 top-0 hidden w-[54%] max-w-[900px] lg:block" aria-hidden>
          <img src="/brand/campus-student.jpg" alt="" className="block h-auto w-full" />
          <div className="absolute inset-y-0 left-0 w-[9%] bg-gradient-to-r from-paper to-transparent" />
          <div className="absolute inset-x-0 bottom-0 h-28 bg-gradient-to-t from-paper to-transparent" />
        </div>

        {/* phones and tablets: the photograph becomes a banner above the welcome */}
        <div className="relative h-56 overflow-hidden sm:h-72 lg:hidden" aria-hidden>
          <img src="/brand/campus-student.jpg" alt="" className="h-full w-full object-cover object-[78%_25%]" />
          <div className="absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t from-paper to-transparent" />
        </div>

        <div className="shell relative grid gap-8 pb-10 pt-2 lg:min-h-[calc(100dvh-68px-140px)] lg:grid-cols-[minmax(0,640px)_1fr] lg:py-12">
          <div>
            <h1 className="display text-[44px] leading-[1.02] sm:text-6xl lg:text-[68px]">
              Let&rsquo;s Discover Your Story, <i className="font-semibold">Together</i>
            </h1>
            <p className="mt-5 max-w-xl font-serif text-[21px] leading-snug text-ink/85 sm:text-[23px]">
              I&rsquo;m Ivy, your AI essay counsellor. I&rsquo;ll help you explore your experiences, uncover what makes you unique and plan a compelling college essay, in your own words.
            </p>

            {resume && (
              <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gold/40 bg-gold-soft/60 p-4 text-sm">
                <span className="flex items-center gap-3">
                  <PlayCircle size={22} className="text-gold-dark" />
                  <span><b className="block">Continue where you left off</b><span className="text-muted">Saved session for {resume.college}</span></span>
                </span>
                <span className="flex gap-2">
                  <button onClick={onResume} className="btn-primary btn-sm">Resume</button>
                  <button onClick={onDiscard} className="btn-ghost btn-sm">Delete</button>
                </span>
              </div>
            )}

            <form onSubmit={submit} className="mt-7 rounded-xl border border-line bg-cream/95 p-5 shadow-card sm:p-6">
              <div className="flex items-center gap-4">
                <IvyAvatar size={60} />
                <div className="rounded-xl rounded-tl-sm bg-brand-soft px-4 py-3">
                  <p className="font-serif text-lg font-semibold leading-tight text-deep">Hi! I&rsquo;m Ivy 👋</p>
                  <p className="font-serif text-[17px] leading-snug text-ink/85">Let&rsquo;s find the perfect story for your college essay.</p>
                </div>
              </div>

              <p className="kicker mt-6">Step 1 of 4 · Your details</p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div className="relative">
                  <label className="sr-only" htmlFor="name">Your name (optional)</label>
                  <User size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-brand" />
                  <input id="name" className="field !pl-10" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Your name (optional)" autoComplete="given-name" />
                </div>
                <div className="relative">
                  <label className="sr-only" htmlFor="college">College</label>
                  <GraduationCap size={17} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-brand" />
                  <input id="college" className="field !pl-10" required value={college} onChange={(e) => setCollege(e.target.value)} maxLength={200} placeholder="College name, e.g. Brown University" />
                </div>
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_132px]">
                <div className="rounded-lg border border-line bg-white px-4 pb-2 pt-3 transition focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/10 hover:border-gold/60">
                  <label htmlFor="prompt" className="flex items-center gap-2 text-sm font-semibold text-ink"><BookOpen size={15} className="text-brand" /> Essay prompt</label>
                  <textarea id="prompt" className="mt-1 min-h-[78px] w-full resize-none bg-transparent text-[13.5px] leading-relaxed text-ink/85 outline-none" required value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={1500} />
                  <p className="text-[11px] text-muted">&ldquo;(this college)&rdquo; is replaced with your college.</p>
                </div>
                <div className="flex flex-col items-center justify-center rounded-lg border border-line bg-mist/70 px-3 py-3 text-center transition focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/10">
                  <label htmlFor="limit" className="flex items-center gap-1.5 text-xs font-semibold text-ink"><FileText size={13} className="text-brand" /> Word limit</label>
                  <input id="limit" type="number" min={50} max={1000} value={limit} onChange={(e) => setLimit(e.target.value)}
                    className="mt-1 w-24 bg-transparent text-center font-serif text-4xl font-bold text-deep outline-none" />
                  <span className="text-xs text-muted">words</span>
                </div>
              </div>
              {!limitOk && <p className="mt-2 text-xs text-warn">Choose between 50 and 1000 words.</p>}
              <div className="mt-4 rounded-lg border border-line bg-mist/40 p-3.5">
                <PrefsPicker value={prefs} onChange={(p) => setPrefs((x) => ({ ...x, ...p }))} />
              </div>
              <Err msg={err} />
              <button className="btn-primary btn-lg mt-4 w-full" disabled={busy || !college.trim() || !limitOk}>
                {busy ? <><Loader2 size={18} className="animate-spin" /> Setting up…</> : <><Play size={16} fill="currentColor" /> Start interview <ArrowRight size={18} /></>}
              </button>
              <p className="mt-3 flex items-start gap-2 text-xs text-muted">
                <ShieldCheck size={14} className="mt-0.5 shrink-0 text-ok" /> Ivy helps you find and plan your story; she never writes your essay or invents details. Only what you share is stored, and you can delete it at any time.
              </p>
            </form>
          </div>
        </div>
      </section>

      {/* what the student gets */}
      <section className="border-t border-line/70 bg-cream/60">
        <div className="shell grid items-center gap-4 py-6 lg:grid-cols-[1fr_auto] lg:gap-8">
          <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {FEATURES.map(({ i: I, t, d, tone }) => (
              <li key={t} className="flex flex-col items-center rounded-xl border border-line bg-cream px-3 py-4 text-center sm:flex-row sm:text-left lg:flex-col lg:text-center">
                <span className={`grid h-12 w-12 shrink-0 place-items-center rounded-full ${tone}`}><I size={21} /></span>
                <span className="mt-2 sm:ml-3 sm:mt-0 lg:ml-0 lg:mt-2.5">
                  <b className="block font-serif text-lg font-bold leading-tight text-deep">{t}</b>
                  <span className="text-[13px] text-muted">{d}</span>
                </span>
              </li>
            ))}
          </ul>
          <p className="text-center font-script text-4xl leading-tight text-deep lg:text-right">
            Your Story.<br className="hidden lg:block" /> Our Guidance.
            <span aria-hidden className="mx-auto mt-1 block h-[3px] w-40 rounded-full bg-gradient-to-r from-transparent via-gold to-transparent lg:ml-auto lg:mr-0" />
          </p>
        </div>
      </section>
    </div>
  );
}
