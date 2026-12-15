"use client";
import { useState } from "react";
import { ArrowRight, BookOpen, Pencil, Check, Flag, Heart, Landmark, Loader2, Puzzle, RefreshCw, Sparkles } from "lucide-react";
import { api, Outline, SessionData, Strategy } from "@/lib/api";
import { Err, Instructions } from "./Shell";

const asList = (v: string[] | string) => (Array.isArray(v) ? v : v ? [v] : []);

export function StrategyView({ session, onNext, onBack }: { session: SessionData; onNext: (o: Outline) => void; onBack: () => void }) {
  const [st, setSt] = useState<Strategy>(session.strategy!);
  const [busy, setBusy] = useState<"" | "regen" | "next">("");
  const [err, setErr] = useState("");

  async function regen() {
    setBusy("regen"); setErr("");
    try { setSt(await api<Strategy>(`/api/sessions/${session.id}/strategy`, "POST")); } catch (e: any) { setErr(e.message); }
    setBusy("");
  }
  async function next() {
    setBusy("next"); setErr("");
    try { onNext(await api<Outline>(`/api/sessions/${session.id}/outline`, "POST")); } catch (e: any) { setErr(e.message); setBusy(""); }
  }

  const blocks: [string, React.ElementType, string | string[]][] = [
    ["Central theme", Sparkles, st.central_theme],
    ["Main message", Flag, st.main_message],
    ["Character & values shown", Heart, st.character_and_values],
    ["College connection", Landmark, st.college_connection],
    ["Future goals connection", Puzzle, st.future_goals_connection],
  ];
  const missing = asList(st.missing_information);

  return (
    <section className="mx-auto max-w-3xl px-5 py-12">
      <h2 className="font-serif text-3xl font-medium">Your essay strategy</h2>
      <div className="card mt-6 border-pine/30 bg-pine-soft/60 p-6">
        <p className="label !text-pine flex items-center gap-2"><BookOpen size={14} /> Strongest personal story</p>
        <p className="font-serif text-xl leading-snug">{st.strongest_story || "—"}</p>
        {st.story_depth && (
          <p className="mt-3 text-sm">
            <span className={`mr-2 rounded-full px-2 py-0.5 text-[11px] font-semibold ${st.story_depth.level === "established" ? "bg-pine text-white" : "border border-clay/50 bg-white text-clay"}`}>
              Depth: {st.story_depth.level === "established" ? "established" : st.story_depth.level === "developing" ? "still developing" : "thin"}
            </span>
            <span className="text-ink/70">{st.story_depth.reason}</span>
          </p>
        )}
      </div>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div className="card p-5">
          <p className="label flex items-center gap-2"><Check size={14} /> What you told us (facts)</p>
          {(st.confirmed_facts?.length ?? 0) > 0
            ? <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">{st.confirmed_facts!.map((x, i) => <li key={i}>{x}</li>)}</ul>
            : <p className="text-sm text-muted">—</p>}
        </div>
        <div className="card p-5">
          <p className="label flex items-center gap-2"><Sparkles size={14} /> What this may suggest (not confirmed)</p>
          {(st.supported_interpretations?.length ?? 0) > 0
            ? <ul className="space-y-2 text-sm leading-relaxed">{st.supported_interpretations!.map((x, i) => <li key={i}>{x.claim}<span className="block text-xs italic text-muted">Based on: {x.evidence}</span></li>)}</ul>
            : <p className="text-sm text-muted">Nothing supported yet.</p>}
          <p className="mt-3 text-xs text-muted">Only keep these if they are true for you.</p>
        </div>
      </div>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        {blocks.map(([t, I, v]) => (
          <div key={t} className="card p-5">
            <p className="label flex items-center gap-2"><I size={14} /> {t}</p>
            {Array.isArray(v) ? (
              <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">{v.map((x, i) => <li key={i}>{x}</li>)}</ul>
            ) : <p className="text-sm leading-relaxed">{v || "—"}</p>}
          </div>
        ))}
        <div className="card border-clay/30 bg-clay-soft/50 p-5">
          <p className="label !text-clay">Missing information</p>
          {missing.length ? <ul className="list-disc space-y-1 pl-5 text-sm">{missing.map((x, i) => <li key={i}>{x}</li>)}</ul> : <p className="flex items-center gap-1.5 text-sm"><Check size={15} className="text-pine" /> Nothing major missing.</p>}
        </div>
      </div>
      <Err msg={err} />
      <div className="mt-6 flex flex-wrap justify-between gap-3">
        <button className="btn-ghost" onClick={onBack}>Edit answers</button>
        <div className="flex gap-3">
          <button className="btn-ghost" onClick={regen} disabled={!!busy}>{busy === "regen" ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} Regenerate</button>
          <button className="btn-primary" onClick={next} disabled={!!busy}>{busy === "next" ? <Loader2 size={16} className="animate-spin" /> : <>Build essay structure <ArrowRight size={16} /></>}</button>
        </div>
      </div>
    </section>
  );
}

export function OutlineView({ session, initial, onBack, onDelete }: { session: SessionData; initial: Outline; onBack: () => void; onDelete: () => void }) {
  const [o, setO] = useState<Outline>(initial);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [saved, setSaved] = useState(false);
  const total = o.sections.reduce((a, s) => a + (Number(s.words) || 0), 0);
  const ok = total === session.word_limit;

  const upd = (i: number, patch: Partial<Outline["sections"][0]>) => {
    setSaved(false);
    setO({ ...o, sections: o.sections.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  };

  async function regen() {
    if (!confirm("Regenerate the structure? Your edits to it will be replaced.")) return;
    setBusy("regen"); setErr("");
    try { setO(await api<Outline>(`/api/sessions/${session.id}/outline`, "POST")); setSaved(false); } catch (e: any) { setErr(e.message); }
    setBusy("");
  }
  async function save() {
    setBusy("save"); setErr("");
    try { await api(`/api/sessions/${session.id}/outline`, "PUT", { sections: o.sections, narrative_flow: o.narrative_flow }); setSaved(true); } catch (e: any) { setErr(e.message); }
    setBusy("");
  }
  async function del() {
    if (!confirm("Delete this brainstorming session and all of its data?")) return;
    await api(`/api/sessions/${session.id}`, "DELETE");
    onDelete();
  }

  const [mode, setMode] = useState<"split" | "edit">("split");

  if (mode === "split") {
    return (
      <section className="mx-auto max-w-4xl space-y-4 px-4 py-6">
        <Instructions lines={[
          "Based on your inputs, a draft essay structure has been created.",
          `This structure outlines your story flow from introduction to conclusion, using only what you told Ivy, and totals exactly ${session.word_limit} words.`,
          "Press Review & Edit Structure to change the word allocations or the guidance for any section.",
        ]} />
        <div className="grad-panel shadow-card">
          <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <h2 className="text-sm font-semibold">Let&rsquo;s start building the essay structure</h2>
            <span className="text-xs text-muted">{o.total_words} words total</span>
          </div>
          <div className="grid md:grid-cols-[1fr_360px]">
            <div className="h-[52vh] min-h-[260px] space-y-4 overflow-y-auto px-5 py-5">
              {session.messages.length === 0 && <p className="text-sm text-muted">No conversation history.</p>}
              {session.messages.map((m, i) => (
                <div key={i} className={`flex items-start gap-3 ${m.role === "student" ? "justify-end" : ""}`}>
                  {m.role === "assistant" && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src="/ivy-static.png" alt="Ivy" width={32} height={32} className="mt-0.5 h-8 w-8 shrink-0 rounded-full" />
                  )}
                  <div className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${m.role === "student" ? "bg-bubble" : ""}`}>{m.content}</div>
                  {m.role === "student" && <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full bg-pine text-xs font-semibold text-white">{(session.student_name || "A").trim().charAt(0).toUpperCase()}</span>}
                </div>
              ))}
            </div>
            <aside className="h-[52vh] min-h-[260px] space-y-5 overflow-y-auto border-t border-line px-5 py-5 text-sm leading-relaxed md:border-l md:border-t-0">
              {o.sections.map((x, i) => (
                <div key={i}>
                  <p className="font-semibold">{x.title}: {x.words} words</p>
                  <p className="mt-1 text-ink/80">{x.discuss}</p>
                  {(x.details?.length ?? 0) > 0 && <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink/70">{x.details.map((d, j) => <li key={j}>{d}</li>)}</ul>}
                  {(x.to_gather?.length ?? 0) > 0 && (
                    <div className="mt-2 rounded-lg bg-clay-soft/60 px-3 py-2">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-clay">Still needed from you</p>
                      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-ink/80">{x.to_gather!.map((g, j) => <li key={j}>{g}</li>)}</ul>
                    </div>
                  )}
                  {x.transition && <p className="mt-1 text-xs italic text-muted">Transition: {x.transition}</p>}
                </div>
              ))}
              {o.narrative_flow && <div><p className="font-semibold">Narrative flow</p><p className="mt-1 text-ink/80">{o.narrative_flow}</p></div>}
            </aside>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button className="btn-ghost" onClick={onBack}>Back to strategy</button>
          <button className="btn-primary" onClick={() => setMode("edit")}><Pencil size={15} /> Review &amp; Edit Structure <ArrowRight size={16} /></button>
        </div>
      </section>
    );
  }

  return (
    <section className="mx-auto max-w-3xl px-5 py-12">
      <h2 className="font-serif text-3xl font-medium">Your essay structure</h2>
      <p className="mt-2 text-muted">A plan for what to write in each part, built from your own words. The writing is yours.</p>
      <div className={`mt-5 flex items-center justify-between rounded-xl px-4 py-2.5 text-sm ${ok ? "bg-pine-soft text-pine" : "bg-clay-soft text-clay"}`}>
        <span className="font-medium">Total allocation</span><span className="font-semibold">{total} / {session.word_limit} words</span>
      </div>
      <div className="mt-4 flex h-2 overflow-hidden rounded-full bg-line">
        {o.sections.map((s, i) => <div key={i} style={{ width: `${(Number(s.words) / session.word_limit) * 100}%` }} className={["bg-pine", "bg-pine/80", "bg-pine/60", "bg-clay", "bg-clay/70"][i % 5]} />)}
      </div>

      <div className="mt-6 space-y-4">
        {o.sections.map((s, i) => (
          <div key={i} className="card p-5">
            <div className="flex items-center justify-between gap-3">
              <h3 className="font-serif text-lg font-semibold"><span className="mr-2 text-clay">{i + 1}.</span>{s.title}</h3>
              <label className="flex items-center gap-1.5 text-xs text-muted">
                <input type="number" min={0} className="field !w-20 !px-2 !py-1.5 text-center" value={s.words} onChange={(e) => upd(i, { words: Number(e.target.value) || 0 })} /> words
              </label>
            </div>
            <label className="label mt-4">What to discuss</label>
            <textarea className="field min-h-[70px]" value={s.discuss} onChange={(e) => upd(i, { discuss: e.target.value })} />
            {(s.details?.length ?? 0) > 0 && (
              <div className="mt-3">
                <p className="label">Details from your conversation</p>
                <ul className="list-disc space-y-1 pl-5 text-sm">{(s.details ?? []).map((d, j) => <li key={j}>{d}</li>)}</ul>
              </div>
            )}
            {(s.to_gather?.length ?? 0) > 0 && (
              <div className="mt-3 rounded-lg bg-clay-soft/60 px-3 py-2">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-clay">Still needed from you</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{s.to_gather!.map((g, j) => <li key={j}>{g}</li>)}</ul>
              </div>
            )}
            <label className="label mt-3">Suggested transition</label>
            <textarea className="field min-h-[56px]" value={s.transition} onChange={(e) => upd(i, { transition: e.target.value })} />
          </div>
        ))}
      </div>

      <div className="card mt-4 p-5">
        <label className="label">Overall narrative flow</label>
        <textarea className="field min-h-[80px]" value={o.narrative_flow} onChange={(e) => { setSaved(false); setO({ ...o, narrative_flow: e.target.value }); }} />
      </div>

      <Err msg={err} />
      <div className="mt-6 flex flex-wrap justify-between gap-3">
        <div className="flex flex-wrap gap-3">
          <button className="btn-ghost" onClick={() => setMode("split")}>Back to overview</button>
          <button className="btn-ghost" onClick={onBack}>Back to strategy</button>
        </div>
        <div className="flex flex-wrap gap-3">
          <button className="btn-ghost" onClick={del}>Delete my data</button>
          <button className="btn-ghost" onClick={regen} disabled={!!busy}>{busy === "regen" ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} Regenerate</button>
          <button className="btn-primary" onClick={save} disabled={!!busy || !ok}>{busy === "save" ? <Loader2 size={16} className="animate-spin" /> : saved ? <><Check size={16} /> Saved</> : "Save edits"}</button>
        </div>
      </div>
      {!ok && <p className="mt-2 text-right text-xs text-clay">Allocations must total exactly {session.word_limit} words to save.</p>}
    </section>
  );
}
