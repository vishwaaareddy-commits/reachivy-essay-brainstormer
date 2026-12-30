"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, BookOpen, ChevronDown, Compass, Eye, GraduationCap, Heart, Lightbulb, Loader2, MessageCircleQuestion, PenLine, Quote, RefreshCw, Sparkles, Target, Wrench } from "lucide-react";
import { ANSWER_FIELDS, api, Item, SessionData } from "@/lib/api";
import { Err } from "./Shell";

const STORY_FIELDS = ANSWER_FIELDS.filter(([k]) => k !== "college" && k !== "future");

/** The three kinds of finding, each with its own colour and icon, used in the legend and on every item. */
function Badge({ said }: { said: boolean }) {
  return said
    ? <span className="pill bg-ok-soft text-ok ring-1 ring-ok/15"><Quote size={10} /> You said</span>
    : <span className="pill bg-gold-soft text-gold-dark ring-1 ring-gold/30"><Sparkles size={10} /> Ivy&rsquo;s reading</span>;
}

/** One finding with its evidence: the student's own words are always a click-free line underneath. */
function Card({ icon: I, title, items, empty }: { icon: React.ElementType; title: string; items: Item[]; empty: string }) {
  return (
    <div className="rounded-xl border border-line bg-cream p-5">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2.5 font-serif text-xl font-bold text-deep"><span className="icon-tile h-8 w-8 rounded-full bg-lav text-brand"><I size={15} /></span>{title}</h3>
        {items.length > 0 && <span className="text-xs font-semibold text-muted">{items.length}</span>}
      </div>
      {items.length === 0 && <p className="mt-3 rounded-xl border border-dashed border-line px-3 py-2.5 text-sm text-muted">{empty}</p>}
      <ul className="mt-3 space-y-2.5">
        {items.map((x, i) => (
          <li key={i} className={`rounded-r-lg border-l-[3px] bg-white/80 py-2.5 pl-3 pr-3 ${x.said ? "border-ok" : "border-gold"}`}>
            <div className="flex items-start justify-between gap-3">
              <p className="text-sm leading-snug">{x.title ? <><b>{x.title}.</b> </> : null}{x.text}</p>
              <Badge said={x.said} />
            </div>
            {x.quote && <p className="mt-1.5 line-clamp-2 font-serif text-[13px] italic leading-snug text-muted" title={x.quote}>&ldquo;{x.quote}&rdquo;</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}
/** Stage 3: what Ivy understood, kept apart into the student's words, Ivy's reading, and what still needs clarifying. */
export function AnalysisStage({ session, onDone }: { session: SessionData; onDone: (s: SessionData) => void }) {
  const [s, setS] = useState<SessionData>(session);
  const [phase, setPhase] = useState<"loading" | "ready" | "error">(session.analysis ? "ready" : "loading");
  const [err, setErr] = useState("");
  const [ans, setAns] = useState<Record<string, string>>(session.answers);
  const [open, setOpen] = useState(false);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState<"" | "clarify" | "report">("");
  const ran = useRef(false);

  async function analyse(body?: { clarification_question: string; clarification_answer: string }) {
    if (!body) setPhase("loading");
    setErr("");
    try {
      const x = await api<SessionData>(`/api/sessions/${s.id}/analysis`, "POST", body);
      setS(x); setAns(x.answers); setPhase("ready"); setReply("");
    } catch (e: any) { setErr(e.message); if (!body) setPhase("error"); }
  }
  useEffect(() => { if (!session.analysis && !ran.current) { ran.current = true; analyse(); } }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const a = s.analysis;
  const set = (k: string, v: string) => setAns((p) => ({ ...p, [k]: v }));

  async function answerClarification() {
    if (!reply.trim() || !a) return;
    setBusy("clarify");
    await analyse({ clarification_question: a.clarification, clarification_answer: reply.trim() });
    setBusy("");
  }
  async function toReport() {
    setBusy("report"); setErr("");
    try {
      const saved = await api<SessionData>(`/api/sessions/${s.id}/answers`, "PATCH", { answers: Object.fromEntries(ANSWER_FIELDS.map(([k]) => [k, ans[k] || ""])) });
      if (saved.report && !saved.report_stale) { onDone(saved); return; } // nothing new: keep the report and its edits
      if (saved.report && !confirm("Your notes changed. Rebuild the report? Edits you made to the current report will be replaced.")) { onDone(saved); return; }
      onDone(await api<SessionData>(`/api/sessions/${s.id}/report`, "POST"));
    } catch (e: any) { setErr(e.message); setBusy(""); }
  }

  if (phase === "loading") {
    return (
      <section className="shell max-w-5xl py-16 text-center" aria-busy="true">
        <Loader2 size={34} className="mx-auto animate-spin text-brand" />
        <h1 className="display mt-6 text-4xl">Ivy is reading back through your interview…</h1>
        <p className="mt-2 text-sm text-muted">Picking out experiences, values, skills and possible themes. This can take up to a minute.</p>
        <div className="mt-10 grid gap-4 md:grid-cols-3" aria-hidden>
          {[0, 1, 2].map((i) => <div key={i} className="card h-40 animate-shimmer bg-[linear-gradient(90deg,#FFFDF7_0%,#F4EFE2_50%,#FFFDF7_100%)] bg-[length:200%_100%]" />)}
        </div>
      </section>
    );
  }
  if (phase === "error" || !a) {
    return (
      <section className="shell max-w-xl py-24 text-center">
        <h1 className="display text-3xl">We couldn&rsquo;t finish the analysis</h1>
        <p className="mt-2 text-sm text-muted">Your conversation is saved. Try again.</p>
        <Err msg={err} />
        <button className="btn-primary mt-5" onClick={() => analyse()}><RefreshCw size={15} /> Try again</button>
      </section>
    );
  }

  const themes = a.themes ?? [];
  const gaps = a.missing ?? [];
  const count = (xs: Item[]) => xs.filter((x) => x.said).length;
  const all = [...a.experiences, ...(a.stories ?? []), ...a.lessons, ...a.traits, ...(a.values ?? []), ...(a.skills ?? []), ...a.perspectives, ...(a.future ? [a.future] : [])];
  const legend = [
    { cls: "border-ok/25 bg-ok-soft/60", icon: <Quote size={15} className="text-ok" />, t: "You said", d: "Backed by your own words", n: count(all) },
    { cls: "border-gold/40 bg-gold-soft/60", icon: <Sparkles size={15} className="text-gold-dark" />, t: "Ivy\u2019s reading", d: "An interpretation for you to check", n: all.length - count(all) },
    { cls: "border-warn/25 bg-warn-soft/70", icon: <MessageCircleQuestion size={15} className="text-warn" />, t: "To clarify", d: "Still missing or unclear", n: a.clarification ? 1 : gaps.length },
  ];
  return (
    <section className="shell animate-rise space-y-6 py-7 pb-28">
      {/* editorial header */}
      <header className="grid gap-8 border-b border-gold/40 pb-8 lg:grid-cols-[1.35fr_1fr] lg:items-end">
        <div>
          <p className="eyebrow">Step 3 of 4 · {s.interview.turns} answers analysed</p>
          <h1 className="display mt-2 text-5xl leading-[1.02] md:text-6xl">Here&rsquo;s what Ivy understood</h1>
          <p className="mt-4 max-w-2xl font-serif text-xl leading-relaxed text-ink/85">{a.summary || "No summary yet."}</p>
        </div>
        {a.strongest_theme && (
          <blockquote className="border-l-[3px] border-gold bg-cream px-6 py-5">
            <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.16em] text-gold-dark"><Target size={13} /> Strongest potential theme</p>
            <p className="mt-2 font-serif text-2xl font-semibold leading-snug text-deep">{a.strongest_theme}</p>
            {a.theme_reason && <p className="mt-2 text-sm leading-relaxed text-muted">{a.theme_reason}</p>}
            <p className="mt-3 text-[11px] text-muted">Ivy&rsquo;s reading: confirm or correct it below.</p>
          </blockquote>
        )}
      </header>
      {/* legend */}
      <div className="grid gap-3 sm:grid-cols-3">
        {legend.map((x) => (
          <div key={x.t} className={`flex items-center gap-3 rounded-2xl border px-4 py-3 ${x.cls}`}>
            <span className="icon-tile h-9 w-9 bg-white shadow-soft">{x.icon}</span>
            <span className="min-w-0 flex-1"><b className="block text-sm">{x.t}</b><span className="text-xs text-muted">{x.d}</span></span>
            <span className="font-serif text-2xl font-semibold text-deep">{x.n}</span>
          </div>
        ))}
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <div className="space-y-5">
          <Card icon={Compass} title="Important experiences" items={a.experiences} empty="No clear experience captured yet." />
          <Card icon={BookOpen} title="Stories you could tell" items={a.stories ?? []} empty="No single scene yet. One specific moment would help." />
          <Card icon={Lightbulb} title="Lessons learned" items={a.lessons} empty="You haven't said what you took from it." />
        </div>
        <div className="space-y-5">
          <Card icon={Sparkles} title="Character traits" items={a.traits} empty="Nothing clearly shown yet." />
          <Card icon={Heart} title="Values" items={a.values ?? []} empty="Nothing clearly shown yet." />
          <Card icon={Wrench} title="Skills" items={a.skills ?? []} empty="Nothing clearly shown yet." />
        </div>
        <div className="space-y-5">
          <Card icon={Eye} title="Perspectives" items={a.perspectives} empty="No change in viewpoint described yet." />
          <Card icon={GraduationCap} title="Link to your future" items={a.future ? [a.future] : []} empty="Add what you want to pursue below." />
          <div className="overflow-hidden rounded-xl border border-warn/30 bg-cream">
            <div className="flex items-center gap-2.5 border-b border-warn/15 bg-warn-soft/70 px-5 py-3.5">
              <span className="icon-tile h-8 w-8 bg-white text-warn shadow-soft"><MessageCircleQuestion size={16} /></span>
              <h3 className="font-serif text-xl font-bold text-deep">To clarify</h3>
            </div>
            <div className="p-5">
              {a.clarification ? (
                <>
                  <p className="text-sm font-semibold leading-snug">{a.clarification}</p>
                  <textarea className="field mt-3 min-h-[90px]" value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Answer in your own words (optional)" maxLength={4000} aria-label="Your answer to Ivy's question" />
                  <button className="btn-primary btn-sm mt-2" onClick={answerClarification} disabled={!reply.trim() || !!busy}>
                    {busy === "clarify" ? <><Loader2 size={14} className="animate-spin" /> Updating analysis…</> : "Add this answer"}
                  </button>
                  <p className="mt-2 text-xs text-muted">Or skip it: the report will list it as something to develop.</p>
                </>
              ) : gaps.length ? (
                <ul className="list-disc space-y-1.5 pl-4 text-sm marker:text-warn">{gaps.map((m, i) => <li key={i}>{m}</li>)}</ul>
              ) : <p className="flex items-center gap-2 text-sm text-muted"><span className="h-1.5 w-1.5 rounded-full bg-ok" /> Nothing important is missing.</p>}
            </div>
          </div>
        </div>
      </div>

      {themes.length > 0 && (
        <div>
          <div className="flex items-end justify-between gap-4">
            <div>
              <p className="kicker">Ivy&rsquo;s reading</p>
              <h2 className="display mt-1 text-4xl">Potential essay themes</h2>
            </div>
          </div>
          <div className="mt-4 grid gap-5 md:grid-cols-3">
            {themes.map((t, i) => (
              <div key={i} className="relative overflow-hidden rounded-xl border border-gold/35 bg-cream p-5">
                <span aria-hidden className="absolute right-4 top-1 font-serif text-6xl font-bold text-gold/20">{i + 1}</span>
                <p className="kicker">Theme {i + 1}</p>
                <p className="mt-2 pr-8 font-serif text-2xl font-bold leading-snug text-deep">{t.title}</p>
                <p className="mt-2 text-sm leading-relaxed text-muted">{t.why}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-line bg-cream p-6">
          <h2 className="flex items-center gap-2.5 font-serif text-2xl font-bold text-deep"><span className="icon-tile h-8 w-8 rounded-full bg-lav text-brand"><GraduationCap size={15} /></span>University and goals</h2>
          <p className="mb-5 mt-1 text-xs text-muted">Optional, a sentence or two each. Anything left blank is listed in the report as something to research.</p>
          <label className="label" htmlFor="f-college">Why {s.college}?</label>
          <textarea id="f-college" className="field min-h-[76px]" maxLength={3000} value={ans.college || ""} onChange={(e) => set("college", e.target.value)} placeholder="A course, programme, person or opportunity that draws you there" />
          <label className="label mt-4" htmlFor="f-future">What do you want to pursue?</label>
          <textarea id="f-future" className="field min-h-[76px]" maxLength={3000} value={ans.future || ""} onChange={(e) => set("future", e.target.value)} placeholder="What you want to study or do, and why" />
        </div>
        <div className="rounded-xl border border-line bg-cream p-6">
          <button className="flex w-full items-center justify-between gap-3 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
            <span className="flex items-center gap-2.5">
              <span className="icon-tile h-8 w-8 rounded-full bg-lav text-brand"><PenLine size={15} /></span>
              <span><span className="block font-serif text-2xl font-bold text-deep">Correct Ivy&rsquo;s notes</span><span className="block text-xs text-muted">Edit anything that is wrong. Only your own details belong here.</span></span>
            </span>
            <ChevronDown size={18} className={`shrink-0 text-muted transition ${open ? "rotate-180" : ""}`} />
          </button>
          {open && (
            <div className="mt-5 animate-rise space-y-4">
              {STORY_FIELDS.map(([k, label]) => (
                <div key={k}>
                  <label className="label" htmlFor={`f-${k}`}>{label}</label>
                  <textarea id={`f-${k}`} className="field min-h-[72px]" maxLength={3000} value={ans[k] || ""} onChange={(e) => set(k, e.target.value)} placeholder="Add details in your own words" />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <Err msg={err} />
      {/* action bar */}
      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-brand/30 bg-paper/95">
        <div className="shell flex items-center justify-between gap-4 py-3">
          <p className="hidden text-sm text-muted sm:block">Happy with this? Ivy will turn it into your <b className="text-ink">essay strategy report</b>.</p>
          <button className="btn-primary btn-lg w-full sm:w-auto" onClick={toReport} disabled={!!busy}>
            {busy === "report" ? <><Loader2 size={16} className="animate-spin" /> Building your report (up to a minute)…</> : <>Create my essay strategy <ArrowRight size={16} /></>}
          </button>
        </div>
      </div>
    </section>
  );
}