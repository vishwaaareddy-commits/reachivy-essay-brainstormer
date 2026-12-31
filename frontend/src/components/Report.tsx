"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowLeft, Check, CheckCircle2, Download, Loader2, Plus, Printer, RefreshCw, Save, Scale, Trash2, X } from "lucide-react";
import { api, Career, Direction, downloadReportPdf, Report, ReportSection, SessionData } from "@/lib/api";
import { Err, Logo, LogoMark } from "./Shell";

// One brand tone per essay section (forest greens, then golds); TEXT keeps the numbers readable on each.
const SHADES = ["bg-[#123D2B]", "bg-[#2E6B47]", "bg-[#6B8F5E]", "bg-[#C99424]", "bg-[#9E7215]"];
const TEXT = ["text-white", "text-white", "text-white", "text-[#252820]", "text-white"];
const SECTIONS: [string, string][] = [["a", "Interview overview"], ["b", "Recommended story"], ["c", "Personal insights"], ["d", "Essay direction"], ["e", "Five-section breakdown"], ["f", "Career analysis"], ["g", "Next steps"]];
const DIRECTION: [keyof Direction, string][] = [
  ["opening", "Suggested opening"], ["narrative", "Narrative direction"], ["key_message", "Key message"],
  ["college_connection", "College connection"], ["closing", "Closing reflection"],
];
const fmtDate = (iso: string) => { try { return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }); } catch { return ""; } };
const EDITABLE = ["summary", "experiences", "lessons", "turning_points", "traits", "values", "skills", "perspectives", "themes", "recommended",
  "direction", "missing", "improvements", "structure", "recommendations", "career"] as const;

/** A textarea that grows with its text, so nothing is hidden behind a scrollbar. Prints as plain text. */
function Area({ value, onChange, label, placeholder, className = "" }: { value: string; onChange: (v: string) => void; label: string; placeholder?: string; className?: string }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const fit = () => { const el = ref.current; if (el) { el.style.height = "auto"; el.style.height = `${el.scrollHeight + 2}px`; } };
  useLayoutEffect(fit, [value]);
  // Also refit when the box changes width (window resize, sidebar layout) or the web fonts finish loading.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let w = el.clientWidth;
    const ro = new ResizeObserver(() => { if (el.clientWidth !== w) { w = el.clientWidth; fit(); } });
    ro.observe(el);
    document.fonts?.ready.then(fit).catch(() => {});
    return () => ro.disconnect();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <textarea ref={ref} rows={1} aria-label={label} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)}
        className={`field resize-none overflow-hidden !border-transparent !bg-mist/50 !py-2.5 !shadow-none leading-relaxed hover:!border-brand/25 hover:!bg-white focus:!border-brand focus:!bg-white print:hidden ${className}`} />
      <p className="hidden whitespace-pre-line text-sm leading-relaxed print:block">{value}</p>
    </>
  );
}

/** An editable list: one box per point, so a long list stays readable. Empty points are dropped when saved. */
function Lines({ title, value, onChange }: { title: string; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div>
      <p className="label">{title}</p>
      <ul className="space-y-2">
        {value.map((x, i) => (
          <li key={i} className={`group flex items-start gap-2 ${x.trim() ? "" : "print:hidden"}`}>
            <span aria-hidden className="mt-[17px] h-1.5 w-1.5 shrink-0 rounded-full bg-violet" />
            <div className="min-w-0 flex-1"><Area label={`${title} ${i + 1}`} value={x} onChange={(v) => onChange(value.map((y, j) => (j === i ? v : y)))} /></div>
            <button type="button" aria-label={`Remove ${title.toLowerCase()} point ${i + 1}`} title="Remove" onClick={() => onChange(value.filter((_, j) => j !== i))}
              className="mt-2 grid h-7 w-7 shrink-0 place-items-center rounded-lg text-muted opacity-60 transition hover:bg-warn-soft hover:text-warn group-hover:opacity-100 print:hidden"><X size={14} /></button>
          </li>
        ))}
      </ul>
      {value.length < 12 && (
        <button type="button" onClick={() => onChange([...value, ""])} className="ml-3.5 mt-2 flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold text-brand hover:bg-brand-soft print:hidden"><Plus size={13} /> Add a point</button>
      )}
    </div>
  );
}

function Block({ id, letter, title, hint, children }: { id: string; letter: string; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <div id={id} className="card scroll-mt-24 p-5 md:p-8 print:border-0 print:p-0">
      <div className="flex items-start gap-4 border-b border-gold/40 pb-4">
        <span aria-hidden className="grid h-11 w-11 shrink-0 place-items-center rounded-full border border-gold bg-gold-soft/60 font-serif text-xl font-bold text-deep print:hidden">{letter}</span>
        <div className="min-w-0">
          <p className="kicker">Section {letter}</p>
          <h2 className="display mt-0.5 text-[32px] leading-tight">{title}</h2>
          {hint && <p className="mt-1 text-xs text-muted print:hidden">{hint}</p>}
        </div>
      </div>
      <div className="mt-6 space-y-6">{children}</div>
    </div>
  );
}

const STATUS: Record<string, [string, string]> = {
  insufficient: ["Not enough information yet", "bg-warn-soft text-warn"], preliminary: ["Preliminary", "bg-gold-soft text-gold-dark"],
  developing: ["Developing", "bg-brand-soft text-brand"], well_supported: ["Well supported by your answers", "bg-ok-soft text-ok"],
};

/** Section F: career interest and suitability. Scores are the AI's estimate from the interview (read-only); text is editable. */
function CareerSection({ c, onChange }: { c: Career; onChange: (c: Career) => void }) {
  const set = (patch: Partial<Career>) => onChange({ ...c, ...patch });
  const [label, tone] = STATUS[c.status] ?? STATUS.preliminary;
  return (
    <Block id="sec-f" letter="F" title="Career Interest & Suitability Analysis" hint="Built from what you said in the interview. Edit anything that is not right for you.">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`pill ${tone}`}>{label}</span>
        <p className="text-xs text-muted">{c.note}</p>
      </div>
      {c.primary?.name && (
        <div className="rounded-r-xl border border-l-[3px] border-line border-l-brand bg-brand-soft/40 p-4">
          <p className="label">Primary career interest</p>
          <p className="font-serif text-[26px] font-bold leading-tight text-deep">{c.primary.name}</p>
          {c.primary.quote && <p className="mt-1 font-serif text-base italic text-ink/80">You said: &ldquo;{c.primary.quote}&rdquo;</p>}
        </div>
      )}
      {c.paths.length > 0 && (
        <div>
          <p className="label">Interest alignment, estimated from your interview</p>
          <ul className="space-y-4">
            {c.paths.map((p, i) => (
              <li key={i} className="rounded-xl border border-line bg-white p-3.5">
                <div className="flex items-center gap-3">
                  <span className={`w-40 shrink-0 truncate text-sm sm:w-52 ${i === 0 ? "font-bold text-deep" : "font-semibold text-ink"}`}>{p.name}</span>
                  <div className="h-3 flex-1 overflow-hidden rounded-full bg-mist" role="meter" aria-label={`${p.name} interest alignment`} aria-valuenow={p.score} aria-valuemin={0} aria-valuemax={100}>
                    <div className={`h-full rounded-full ${i === 0 ? "bg-brand" : p.basis === "said" ? "bg-ok" : "bg-gold"}`} style={{ width: `${Math.max(3, p.score)}%` }} />
                  </div>
                  <span className="w-11 shrink-0 text-right font-serif text-xl font-bold tabular-nums text-deep">{p.score}%</span>
                </div>
                <div className="mt-2 flex flex-wrap items-start gap-2">
                  <span className={`pill mt-2 ${p.basis === "said" ? "bg-ok-soft text-ok" : "bg-gold-soft text-gold-dark"}`}>{p.basis === "said" ? "You said" : "Ivy\u2019s reading"}</span>
                  <div className="min-w-0 flex-1"><Area label={`Why ${p.name}`} value={p.reason} onChange={(v) => set({ paths: c.paths.map((x, j) => (j === i ? { ...x, reason: v } : x)) })} /></div>
                </div>
                {p.evidence && <p className="ml-1 mt-1 font-serif text-sm italic text-muted">&ldquo;{p.evidence}&rdquo;</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(c.recommended || c.status !== "insufficient") && (
        <div><p className="label">Recommended career direction</p><Area label="Recommended career direction" value={c.recommended} onChange={(v) => set({ recommended: v })} /></div>
      )}
      <div className="grid gap-6 xl:grid-cols-2">
        <Lines title="Strengths and interests that support the match" value={c.strengths} onChange={(v) => set({ strengths: v })} />
        <Lines title="Skills to develop" value={c.develop} onChange={(v) => set({ develop: v })} />
        <Lines title="Alternative career paths" value={c.alternatives} onChange={(v) => set({ alternatives: v })} />
        <Lines title="Practical next steps" value={c.next_steps} onChange={(v) => set({ next_steps: v })} />
        <Lines title="Beginner projects" value={c.projects} onChange={(v) => set({ projects: v })} />
        <Lines title="Still to explore" value={c.to_explore} onChange={(v) => set({ to_explore: v })} />
      </div>
    </Block>
  );
}

type Props = {
  session: SessionData; draft: Report | null; onDraft: (r: Report | null) => void; onSaved: (r: Report) => void;
  onBack: () => void; onRegen: (s: SessionData) => void; onDelete: () => void;
};

/** Stage 4: the editable Essay Strategy Report. Edits are saved with the session and are what the PDF contains. */
export function ReportStage({ session, draft, onDraft, onSaved, onBack, onRegen, onDelete }: Props) {
  const [r, setR] = useState<Report>(draft ?? session.report!);
  const [dirty, setDirty] = useState(!!draft);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<"" | "pdf" | "regen">("");
  const [err, setErr] = useState("");
  const [downloaded, setDownloaded] = useState("");
  const [savedAt, setSavedAt] = useState(session.report?.updated_at || "");
  const latest = useRef(r);
  const revision = useRef(0);
  const queue = useRef<Promise<boolean>>(Promise.resolve(true));

  const limit = r.profile.word_limit;
  const total = r.structure.reduce((a, x) => a + (Number(x.words) || 0), 0);
  const ok = total === limit && r.structure.every((x) => x.words >= 1 && Number.isInteger(x.words));
  const problem = ok ? "" : total !== limit
    ? `The five sections add up to ${total} words; they must total exactly ${limit}.`
    : "Every section needs a whole number of words, at least 1.";
  const name = r.profile.student_name || "Student";

  function upd(patch: Partial<Report>) {
    const next = { ...latest.current, ...patch };
    latest.current = next; revision.current++;
    setR(next); setDirty(true); setDownloaded(""); onDraft(next);
  }
  const updSec = (i: number, patch: Partial<ReportSection>) => upd({ structure: r.structure.map((x, j) => (j === i ? { ...x, ...patch } : x)) });

  /** Saves run one after another. The screen keeps what is being typed; only the saved copy is updated. */
  function save(): Promise<boolean> {
    queue.current = queue.current.then(async () => {
      const at = revision.current, now = latest.current;
      if (now.structure.reduce((a, x) => a + x.words, 0) !== limit || now.structure.some((x) => x.words < 1)) return false;
      setSaving(true);
      try {
        const saved = await api<Report>(`/api/sessions/${session.id}/report`, "PUT", Object.fromEntries(EDITABLE.filter((k) => now[k] !== undefined).map((k) => [k, now[k]])));
        onSaved(saved); setSavedAt(saved.updated_at || new Date().toISOString()); setErr("");
        if (revision.current === at) { setDirty(false); onDraft(null); }
        setSaving(false); return true;
      } catch (e: any) { setErr(`Could not save your edits: ${e.message}`); setSaving(false); return false; }
    });
    return queue.current;
  }

  useEffect(() => {
    if (!dirty || !ok) return;
    const t = setTimeout(save, 1500);
    return () => clearTimeout(t);
  }, [r, dirty, ok]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  async function pdf() {
    setDownloaded(""); setErr("");
    if (!ok) { setErr(`${problem} Fix this before downloading, so the PDF matches your plan.`); return; }
    setBusy("pdf");
    try {
      if (dirty && !(await save())) throw new Error("Your latest edits could not be saved, so the PDF was not created.");
      setDownloaded(await downloadReportPdf(session.id));
    } catch (e: any) { setErr(e.message); }
    setBusy("");
  }
  async function back() {
    if (dirty && ok) await save();
    onBack();
  }
  async function regen() {
    if (!confirm(r.edited || dirty ? "Regenerate the report? Your edits to it will be replaced." : "Regenerate the report from your interview?")) return;
    setBusy("regen"); setErr("");
    try { onRegen(await api<SessionData>(`/api/sessions/${session.id}/report`, "POST")); } catch (e: any) { setErr(e.message); setBusy(""); }
  }
  async function del() {
    if (!confirm("Delete this brainstorming session and all of its data?")) return;
    await api(`/api/sessions/${session.id}`, "DELETE").catch(() => {});
    onDelete();
  }
  /** Give or take the difference from the largest sections, keeping every section at least 1 word. */
  function balance() {
    const words = r.structure.map((x) => Math.max(1, Math.round(x.words) || 1));
    let diff = limit - words.reduce((a, b) => a + b, 0);
    while (diff !== 0) {
      const i = words.indexOf(Math.max(...words));
      const step = diff > 0 ? diff : Math.max(diff, 1 - words[i]);
      words[i] += step; diff -= step;
    }
    upd({ structure: r.structure.map((x, i) => ({ ...x, words: words[i] })) });
  }

  const rec = r.recommended, way = r.direction ?? {};
  const setRec = (k: "theme" | "why" | "story" | "message") => (v: string) => upd({ recommended: { ...rec, [k]: v } });
  const downloadButton = (extra = "") => (
    <button className={`btn-primary ${extra}`} onClick={pdf} disabled={!!busy}>
      {busy === "pdf" ? <><Loader2 size={17} className="animate-spin" /> Preparing PDF…</> : <><Download size={17} /> Download PDF</>}
    </button>
  );
  const saveState = !ok ? `${total} / ${limit} words` : saving ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? `Saved ${new Date(savedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "All changes saved";
  const bar = (h: string, nums = true) => (
    <div className={`flex ${h} gap-0.5 overflow-hidden rounded-lg bg-lav`} aria-hidden>
      {r.structure.map((x, i) => (
        <div key={i} style={{ width: `${(x.words / Math.max(total, limit)) * 100}%` }} className={`grid place-items-center overflow-hidden text-[11px] font-bold transition-[width] ${SHADES[i]} ${TEXT[i]}`}>{nums ? x.words : null}</div>
      ))}
    </div>
  );

  return (
    <section className="shell py-7 lg:grid lg:grid-cols-[290px_minmax(0,1fr)] lg:items-start lg:gap-8 print:block print:max-w-none print:p-0">
      {/* sidebar (desktop): download, save state, word budget, sections, actions */}
      <aside className="hidden self-stretch lg:block print:hidden">{/* full column height, so the panel can stay in view */}
        <div className="sticky top-20 max-h-[calc(100dvh-6rem)] space-y-3 overflow-y-auto pb-2 [scrollbar-width:thin]">
          <div className="card p-5">
            <div className="flex items-center gap-3">
              <LogoMark size={38} />
              <div className="min-w-0">
                <p className="truncate text-sm font-bold">{name}</p>
                <p className="truncate text-xs text-muted">{r.profile.college}</p>
              </div>
            </div>
            {downloadButton("mt-4 w-full !py-3.5")}
            <p className={`mt-2.5 flex items-center justify-center gap-1.5 text-xs ${!ok ? "font-semibold text-warn" : "text-muted"}`} aria-live="polite">
              {ok && !dirty && !saving && <Check size={13} className="text-ok" />} {saveState}
            </p>
            <div className="mt-3 flex gap-2">
              {dirty && ok && <button className="btn-ghost btn-sm flex-1" onClick={() => save()} disabled={saving}><Save size={13} /> Save</button>}
              <button className="btn-ghost btn-sm flex-1" onClick={() => window.print()}><Printer size={13} /> Print</button>
            </div>
          </div>

          <div className="card p-5">
            <div className="flex items-center justify-between">
              <p className="font-serif text-lg font-bold text-deep">Word budget</p>
              <span className={`pill ${ok ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"}`}>{ok ? <Check size={11} /> : <AlertTriangle size={11} />} {total} / {limit}</span>
            </div>
            <div className="mt-3">{bar("h-2", false)}</div>
            <ul className="mt-3 space-y-1">
              {r.structure.map((x, i) => (
                <li key={i} className="flex items-center gap-2 text-xs">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${SHADES[i]}`} />
                  <span className="min-w-0 flex-1 truncate text-muted">{x.title || `Section ${i + 1}`}</span>
                  <span className="font-semibold tabular-nums">{x.words}</span>
                </li>
              ))}
            </ul>
            {!ok && <button className="btn-primary btn-sm mt-3 w-full" onClick={balance}><Scale size={13} /> Balance to {limit}</button>}
          </div>

          <nav className="card p-2" aria-label="Report sections">
            {SECTIONS.map(([k, t]) => (
              <a key={k} href={`#sec-${k}`} className="flex items-center gap-3 rounded-xl px-3 py-1.5 text-sm text-ink/80 transition hover:bg-mist hover:text-ink">
                <span className="grid h-6 w-6 place-items-center rounded-full border border-gold/60 font-serif text-sm font-bold text-deep">{k.toUpperCase()}</span>{t}
              </a>
            ))}
          </nav>

          <div className="flex flex-col gap-1 px-1">
            <button className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-semibold text-muted hover:bg-white hover:text-ink" onClick={back}><ArrowLeft size={13} /> Back to analysis</button>
            <button className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-semibold text-muted hover:bg-white hover:text-ink disabled:opacity-50" onClick={regen} disabled={!!busy}>
              {busy === "regen" ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} {busy === "regen" ? "Regenerating…" : "Regenerate report"}
            </button>
            <button className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-semibold text-muted hover:bg-warn-soft hover:text-warn" onClick={del}><Trash2 size={13} /> Delete my data</button>
          </div>
        </div>
      </aside>

      <div className="min-w-0 animate-rise space-y-6 print:space-y-4">
        {/* cover: a formal report title page */}
        <div className="relative overflow-hidden rounded-xl border border-gold/50 bg-cream p-2 shadow-card">
          <div className="relative rounded-lg border border-gold/30 px-6 py-7 md:px-10 md:py-9">
            <div className="grid gap-6 md:grid-cols-[1fr_auto] md:items-start">
              <div className="min-w-0">
                <span className="flex items-center gap-3"><Logo size={46} /><span aria-hidden className="h-8 w-px bg-gold/50" /><span className="font-serif text-lg italic text-ink">Essay Strategy</span></span>
                <p className="eyebrow mt-7">College essay counselling · Step 4 of 4</p>
                <h1 className="display mt-1 text-5xl leading-[1.02] md:text-6xl">Essay Strategy Report</h1>
                <div className="gold-rule mt-4 max-w-md text-[10px]" aria-hidden>◆</div>
              </div>
              <img src="/brand/excellence-15.png" alt="ReachIvy: 15 Years of Excellence" className="hidden w-36 md:block lg:w-40" />
            </div>
            <dl className="mt-6 grid gap-x-8 gap-y-3 border-y border-line py-4 sm:grid-cols-3">
              {[["Prepared for", name], ["College", r.profile.college], ["Created", fmtDate(r.generated_at)]].map(([k, v]) => (
                <div key={k} className="min-w-0">
                  <dt className="text-[10.5px] font-bold uppercase tracking-[0.16em] text-gold-dark">{k}</dt>
                  <dd className="mt-0.5 truncate font-serif text-xl font-semibold text-deep">{v}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-4">
              <p className="text-[10.5px] font-bold uppercase tracking-[0.16em] text-gold-dark">Essay prompt · {limit} words</p>
              <p className="mt-1 font-serif text-lg italic leading-snug text-ink/85">&ldquo;{r.profile.prompt}&rdquo;</p>
            </div>
            <div className="mt-6 flex flex-wrap gap-3 print:hidden">
              {downloadButton("btn-lg")}
              <button className="btn-ghost lg:hidden" onClick={() => window.print()}><Printer size={16} /> Print</button>
            </div>
          </div>
        </div>
        {downloaded && <p role="status" className="flex items-center gap-2 rounded-xl border border-ok/30 bg-ok-soft px-4 py-3 text-sm text-ok print:hidden"><CheckCircle2 size={17} /> Downloaded {downloaded}. Check your downloads folder.</p>}
        {session.report_stale && (
          <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn-soft px-4 py-2.5 text-sm text-warn print:hidden"><AlertTriangle size={16} className="mt-0.5 shrink-0" /> You added or changed information after this report was made. Press Regenerate to include it.</p>
        )}

        <nav className="flex gap-2 overflow-x-auto pb-1 lg:hidden print:hidden" aria-label="Report sections">
          {SECTIONS.map(([k, t]) => <a key={k} href={`#sec-${k}`} className="chip shrink-0 !py-1 !text-xs">{k.toUpperCase()} · {t}</a>)}
        </nav>
        <p className="flex items-center gap-2 text-xs text-muted print:hidden"><span className="h-1.5 w-1.5 rounded-full bg-violet" /> Everything in this report is editable. Click any text to change it; edits save automatically.</p>

        <Block id="sec-a" letter="A" title="Interview overview">
          <Area label="Interview summary" value={r.summary} onChange={(v) => upd({ summary: v })} className="!text-[15px]" />
        </Block>

        <Block id="sec-b" letter="B" title="Recommended story">
          <div className="relative overflow-hidden rounded-r-xl border border-l-[3px] border-line border-l-gold bg-gold-soft/30 p-5 md:p-6">
            <p className="label !text-gold-dark">Recommended theme</p>
            <Area label="Recommended theme" value={rec.theme} onChange={setRec("theme")} className="!font-serif !text-[28px] font-bold !text-deep" />
            <div className="mt-5 grid gap-5 md:grid-cols-3">
              <div><p className="label">Main story</p><Area label="Main story" value={rec.story ?? ""} onChange={setRec("story")} /></div>
              <div><p className="label">Why it is relevant</p><Area label="Why it is relevant" value={rec.why} onChange={setRec("why")} /></div>
              <div><p className="label">Central message</p><Area label="Central message" value={rec.message ?? ""} onChange={setRec("message")} /></div>
            </div>
          </div>
          {r.themes.length > 0 && (
            <div>
              <p className="label">Other angles worth considering</p>
              <div className="grid gap-3 md:grid-cols-2">
                {r.themes.map((t, i) => {
                  const set = (patch: Partial<typeof t>) => upd({ themes: r.themes.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
                  return (
                    <div key={i} className="rounded-xl border border-line bg-white p-3">
                      <div className="flex items-start gap-2">
                        <div className="flex-1"><Area label="Theme title" value={t.title} onChange={(v) => set({ title: v })} className="font-semibold" /></div>
                        <span className={`pill mt-2.5 ${t.strength === "strong" ? "bg-ok-soft text-ok" : t.strength === "needs development" ? "bg-warn-soft text-warn" : "bg-lav text-brand"}`}>{t.strength}</span>
                      </div>
                      <div className="mt-2"><Area label="Theme description" value={t.description} onChange={(v) => set({ description: v })} /></div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </Block>

        <Block id="sec-c" letter="C" title="Personal insights" hint="Delete anything that is not true for you. Items marked as Ivy's inference are suggestions, not facts.">
          <div className="grid gap-6 xl:grid-cols-2">
            <Lines title="Character" value={r.traits} onChange={(v) => upd({ traits: v })} />
            <Lines title="Values" value={r.values ?? []} onChange={(v) => upd({ values: v })} />
            <Lines title="Skills" value={r.skills ?? []} onChange={(v) => upd({ skills: v })} />
            <Lines title="Perspectives" value={r.perspectives ?? []} onChange={(v) => upd({ perspectives: v })} />
          </div>
          <Lines title="Important experiences" value={r.experiences} onChange={(v) => upd({ experiences: v })} />
          <div className="grid gap-6 xl:grid-cols-2">
            <Lines title="Lessons learned" value={r.lessons} onChange={(v) => upd({ lessons: v })} />
            <Lines title="Turning points" value={r.turning_points} onChange={(v) => upd({ turning_points: v })} />
          </div>
        </Block>

        <Block id="sec-d" letter="D" title="Essay direction" hint="Guidance to write from. The sentences in your essay should be your own.">
          <div className="divide-y divide-line overflow-hidden rounded-2xl border border-line">
            {DIRECTION.map(([k, label]) => (
              <div key={k} className="grid gap-1.5 bg-white p-3 md:grid-cols-[190px_1fr] md:gap-4">
                <p className="label md:pt-3">{label}</p>
                <div><Area label={label} value={way[k] ?? ""} onChange={(v) => upd({ direction: { ...way, [k]: v } })} /></div>
              </div>
            ))}
          </div>
        </Block>

        <Block id="sec-e" letter="E" title="Five-section essay breakdown" hint={`Titles, descriptions and word budgets are yours to change. The total must stay at exactly ${limit}.`}>
          <div className="rounded-xl border border-gold/40 bg-gold-soft/25 p-4 md:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p role="status" className={`flex items-center gap-2 font-serif text-4xl font-bold ${ok ? "text-deep" : "text-warn"}`}>
                {total} <span className="font-sans text-sm font-medium text-muted">/ {limit} words</span>
                <span className={`pill font-sans ${ok ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"}`}>{ok ? <><Check size={11} /> Balanced</> : <><AlertTriangle size={11} /> Off by {Math.abs(limit - total)}</>}</span>
              </p>
              {!ok && <button className="btn-primary btn-sm print:hidden" onClick={balance}><Scale size={13} /> Balance to {limit}</button>}
            </div>
            <div className="mt-3">{bar("h-9")}</div>
            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
              {r.structure.map((x, i) => (
                <div key={i} className="flex items-center gap-2 text-xs">
                  <span className={`h-2.5 w-2.5 shrink-0 rounded-sm ${SHADES[i]}`} />
                  <span className="min-w-0 truncate text-muted">{x.title || `Section ${i + 1}`}</span>
                  <span className="ml-auto font-semibold tabular-nums">{total ? Math.round((x.words / total) * 100) : 0}%</span>
                </div>
              ))}
            </div>
            {!ok && <p className="mt-2 text-xs text-warn print:hidden">{problem} Edits are not saved until it does.</p>}
            {r.allocation_reason && <p className="mt-2 text-xs leading-relaxed text-muted">{r.allocation_reason}</p>}
          </div>
          {r.structure.map((x, i) => (
            <div key={i} className="break-inside-avoid overflow-hidden rounded-xl border border-line bg-white">
              <div className="relative flex items-center gap-2 border-b border-line bg-cream py-2.5 pl-4 pr-3">
                <span aria-hidden className={`absolute inset-y-0 left-0 w-1 ${SHADES[i]}`} />
                <span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-sm font-bold ${SHADES[i]} ${TEXT[i]}`}>{i + 1}</span>
                <input aria-label={`Section ${i + 1} title`} value={x.title} maxLength={120} onChange={(e) => updSec(i, { title: e.target.value })}
                  className="min-w-0 flex-1 rounded-md bg-transparent px-2 py-1.5 font-serif text-xl font-bold text-deep outline-none hover:bg-mist focus:bg-white focus:ring-2 focus:ring-brand/20" />
                <input type="number" min={1} aria-label={`${x.title || `Section ${i + 1}`} words`} value={x.words || ""} onChange={(e) => updSec(i, { words: Math.max(0, Math.round(Number(e.target.value) || 0)) })}
                  className="w-20 rounded-md border border-line bg-white px-2 py-1.5 text-center text-sm font-bold text-ink outline-none focus:border-brand focus:ring-4 focus:ring-brand/10" />
                <span className="text-xs font-semibold text-muted">words</span>
              </div>
              <div className="space-y-5 p-4 md:p-5">
                <div><p className="label">What this section covers</p><Area label={`Section ${i + 1} description`} value={x.guidance} onChange={(v) => updSec(i, { guidance: v })} /></div>
                <div className="grid gap-5 xl:grid-cols-2">
                  <Lines title="From your interview" value={x.details} onChange={(v) => updSec(i, { details: v })} />
                  <Lines title="Still needed from you" value={x.to_gather} onChange={(v) => updSec(i, { to_gather: v })} />
                </div>
              </div>
            </div>
          ))}
        </Block>

        {r.career && <CareerSection c={r.career} onChange={(career) => upd({ career })} />}

        <Block id="sec-g" letter="G" title="Recommendations and next steps">
          <Lines title="Recommendations" value={r.recommendations} onChange={(v) => upd({ recommendations: v })} />
          <div className="grid gap-6 xl:grid-cols-2">
            <Lines title="How to strengthen the essay" value={r.improvements} onChange={(v) => upd({ improvements: v })} />
            <Lines title="Information still to gather" value={r.missing} onChange={(v) => upd({ missing: v })} />
          </div>
        </Block>

        <p className="hidden text-xs text-muted print:block">This report is a plan to help you write your own essay. It uses only what you told Ivy and is not a draft for submission.</p>

        <Err msg={err} />
        {/* action bar (phones and tablets; the sidebar does this on desktop) */}
        <div className="sticky bottom-3 z-10 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gold/40 bg-cream px-3 py-3 shadow-card lg:hidden print:hidden">
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn-ghost btn-sm" onClick={back} aria-label="Back to analysis"><ArrowLeft size={14} /> <span className="hidden sm:inline">Analysis</span></button>
            <button className="btn-ghost btn-sm" onClick={regen} disabled={!!busy} aria-label="Regenerate report">{busy === "regen" ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} <span className="hidden sm:inline">{busy === "regen" ? "Regenerating…" : "Regenerate"}</span></button>
            <button className="btn-ghost btn-sm" onClick={del} aria-label="Delete my data"><Trash2 size={14} /> <span className="hidden sm:inline">Delete my data</span></button>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className={`text-xs ${!ok ? "font-semibold text-warn" : "hidden text-muted sm:inline"}`} aria-live="polite">{saveState}</span>
            {dirty && ok && <button className="btn-ghost btn-sm" onClick={() => save()} disabled={saving}><Save size={14} /> Save</button>}
            {downloadButton("btn-sm")}
          </div>
        </div>
      </div>
    </section>
  );
}
