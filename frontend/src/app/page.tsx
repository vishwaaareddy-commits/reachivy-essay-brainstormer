"use client";
import { useEffect, useState } from "react";
import { api, Health, HttpError, Report, SessionData, Unreachable } from "@/lib/api";
import { Header, MockBanner } from "@/components/Shell";
import { DetailsScreen } from "@/components/Intro";
import { Interview } from "@/components/Interview";
import { AnalysisStage } from "@/components/Analysis";
import { ReportStage } from "@/components/Report";

// 1 details, 2 interview, 3 analysis, 4 essay strategy report
const KEY = "reachivy-session";

/** Where a saved session should reopen: the report if it exists, the analysis once the interview ended, else the interview. */
const stepFor = (x: SessionData) => (x.report ? 4 : x.interview?.phase !== "interview" ? 3 : 2);

export default function Home() {
  const [step, setStep] = useState(1);
  const [s, setS] = useState<SessionData | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState("");
  const [resume, setResume] = useState<SessionData | null>(null);
  const [draft, setDraft] = useState<Report | null>(null); // report edits not yet saved (e.g. words don't total the limit)

  // Health check, retried every few seconds while the server is unreachable (e.g. still starting), so the page recovers
  // by itself. The saved session is looked up once the server answers; it is forgotten only if the server says it is gone.
  useEffect(() => {
    let stop = false, timer: ReturnType<typeof setTimeout>;
    const id = localStorage.getItem(KEY);
    const check = async (attempt: number) => {
      try {
        const h = await api<Health>("/api/health");
        if (stop) return;
        setHealth(h);
        setDown(h.database ? "" : "The backend is running but cannot reach the database. Start it with: npm run db");
        if (id) api<SessionData>(`/api/sessions/${id}`).then(setResume)
          .catch((e) => { if (e instanceof HttpError && e.status === 404) localStorage.removeItem(KEY); });
      } catch (e: any) {
        if (stop) return;
        setDown(e instanceof Unreachable ? `${e.message} Retrying automatically…` : e.message);
        timer = setTimeout(() => check(attempt + 1), Math.min(10000, 2000 + attempt * 1000));
      }
    };
    check(0);
    return () => { stop = true; clearTimeout(timer); };
  }, []);

  useEffect(() => { window.scrollTo(0, 0); }, [step]);

  const created = (x: SessionData) => { localStorage.setItem(KEY, x.id); setS(x); setDraft(null); setStep(2); };
  const leave = () => { setS(null); setStep(1); };
  const reset = () => { localStorage.removeItem(KEY); setResume(null); setDraft(null); leave(); };
  const home = () => {
    if (step === 1) return;
    if (confirm("Leave this session? Your progress is saved, and you can resume it from the start page in this browser.")) { setResume(s); leave(); }
  };
  const open = async () => {
    if (!resume) return;
    // Always reload: the copy fetched when the page opened may be out of date.
    try { const x = await api<SessionData>(`/api/sessions/${resume.id}`); setDown(""); setS(x); setStep(stepFor(x)); }
    catch (e: any) { setDown(e.message); }
  };
  const discard = async () => {
    if (!resume || !confirm("Delete the saved session and all of its data?")) return;
    await api(`/api/sessions/${resume.id}`, "DELETE").catch(() => {});
    reset();
  };

  const mock = health?.mock_mode || s?.mock_mode;
  return (
    <>
      {mock && <MockBanner />}
      {down && <div className="bg-warn-soft px-5 py-2 text-center text-sm text-warn print:hidden">{down}</div>}
      <Header step={step} onHome={home} session={step >= 2 ? s : null} />
      <main>
        {step === 1 && <DetailsScreen onCreated={created} resume={resume} onResume={open} onDiscard={discard} />}
        {step === 2 && s && <Interview key={s.id} session={s} onDone={(x) => { setS(x); setStep(3); }} />}
        {step === 3 && s && <AnalysisStage key={s.id} session={s} onDone={(x) => { setS(x); setStep(4); }} />}
        {step === 4 && s?.report && (
          <ReportStage
            key={s.report.id}
            session={s}
            draft={draft?.id === s.report.id ? draft : null}
            onDraft={setDraft}
            onSaved={(report) => setS((p) => (p ? { ...p, report } : p))}
            onBack={() => setStep(3)}
            onRegen={(x) => { setDraft(null); setS(x); }}
            onDelete={reset}
          />
        )}
      </main>
    </>
  );
}
