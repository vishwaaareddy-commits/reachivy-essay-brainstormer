"use client";
import { useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowRight, Loader2 } from "lucide-react";
import { ANSWER_FIELDS, api, Readiness, SessionData } from "@/lib/api";
import { Err } from "./Shell";

export function Review({ session, onNext, onBack }: { session: SessionData; onNext: (s: SessionData) => void; onBack: () => void }) {
  const [ans, setAns] = useState<Record<string, string>>(session.answers);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const missing = ANSWER_FIELDS.filter(([k]) => !ans[k]?.trim()).length;

  const [gate, setGate] = useState<Readiness | null>(null);
  const gateRef = useRef<HTMLDivElement>(null);
  useEffect(() => { if (gate) gateRef.current?.scrollIntoView({ behavior: "smooth", block: "center" }); }, [gate]);

  // Self-heal: if this screen opened with every field empty but the server has answers, load them.
  useEffect(() => {
    if (Object.values(ans).some((v) => v?.trim())) return;
    api<SessionData>(`/api/sessions/${session.id}`)
      .then((r) => { if (Object.values(r.answers || {}).some((v) => v?.trim())) setAns(r.answers); })
      .catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const clean = () => Object.fromEntries(ANSWER_FIELDS.map(([k]) => [k, ans[k] || ""]));

  async function generate() {
    setBusy(true); setErr("");
    try {
      await api(`/api/sessions/${session.id}/strategy`, "POST");
      onNext(await api<SessionData>(`/api/sessions/${session.id}`));
    } catch (e: any) { setErr(e.message); setBusy(false); }
  }

  // Save edits, then check readiness. Only a ready set of answers goes straight to the strategy.
  async function next() {
    if (missing === ANSWER_FIELDS.length) { setErr("Add at least one answer first, or go back and keep talking with Ivy."); return; }
    setBusy(true); setErr(""); setGate(null);
    try {
      await api(`/api/sessions/${session.id}/answers`, "PATCH", { answers: clean() });
      const r = await api<Readiness>(`/api/sessions/${session.id}/readiness`, "POST");
      if (r.ready) { await generate(); return; }
      setGate(r); setBusy(false);
    } catch (e: any) { setErr(e.message); setBusy(false); }
  }

  return (
    <section className="mx-auto max-w-3xl px-5 py-12">
      <h2 className="font-serif text-3xl font-medium">Here&rsquo;s what we heard</h2>
      <p className="mt-2 text-muted">Correct anything that&rsquo;s off and fill in what&rsquo;s missing. Only your own details should be here.</p>
      {session.mock_mode && <p className="mt-3 rounded-xl bg-clay-soft px-4 py-2 text-xs text-clay">Mock mode: your replies were placed into fields in order. Please move them to the right place.</p>}
      {missing > 0 && (
        <p className="mt-4 flex items-center gap-2 text-sm text-clay"><AlertCircle size={15} /> {missing} area{missing > 1 ? "s" : ""} still empty. Add them for a stronger plan, or go back to talk more.</p>
      )}
      <div className="mt-6 space-y-4">
        {ANSWER_FIELDS.map(([k, label], i) => (
          <div key={k} className="card p-5">
            <label className="label flex items-center gap-2"><span className="grid h-5 w-5 place-items-center rounded-full bg-pine-soft text-[10px] text-pine">{i + 1}</span>{label}</label>
            <textarea className="field min-h-[84px]" maxLength={3000} value={ans[k] || ""} onChange={(e) => setAns({ ...ans, [k]: e.target.value })} placeholder="Add details in your own words" />
          </div>
        ))}
      </div>
      {gate && (
        <div ref={gateRef} className="card mt-6 border-clay/40 bg-clay-soft/40 p-5">
          <h3 className="text-base font-semibold">Not enough yet for a strong essay strategy</h3>
          <p className="mt-1 text-sm text-ink/70">We only use what you&rsquo;ve actually told us, so the areas marked Needs detail or Missing still need it. Keep brainstorming with Ivy, or generate a strategy anyway and it will show what is missing.</p>
          {gate.next_question && <p className="mt-3 text-sm font-medium">Most useful question to answer next: <span className="italic">{gate.next_question}</span></p>}
          <ul className="mt-4 space-y-3">
            {gate.areas.map((a) => (
              <li key={a.key} className="text-sm">
                <div className="flex items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${a.status === "ready" ? "bg-pine-soft text-pine" : a.status === "thin" ? "bg-white text-clay border border-clay/40" : "bg-clay text-white"}`}>
                    {a.status === "ready" ? "Ready" : a.required === false ? "Optional" : a.status === "thin" ? "Needs detail" : "Missing"}
                  </span>
                  <span className="font-medium">{a.label}</span>
                </div>
                {a.status !== "ready" && (
                  <p className="mt-1 pl-1 text-ink/70">{a.gap}{a.next_question && <span className="block italic text-muted">Ivy might ask: {a.next_question}</span>}</p>
                )}
              </li>
            ))}
          </ul>
          <div className="mt-5 flex flex-wrap gap-3">
            <button className="btn-primary" onClick={onBack}>Keep brainstorming</button>
            <button className="btn-ghost" onClick={generate} disabled={busy}>Generate strategy anyway</button>
          </div>
        </div>
      )}
      <Err msg={err} />
      <div className="mt-6 flex justify-between gap-3">
        <button className="btn-ghost" onClick={onBack}>Back to conversation</button>
        <button className="btn-primary" onClick={next} disabled={busy}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <>Check readiness &amp; build strategy <ArrowRight size={16} /></>}
        </button>
      </div>
    </section>
  );
}
