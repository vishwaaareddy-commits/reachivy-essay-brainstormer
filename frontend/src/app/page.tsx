"use client";
import { useEffect, useState } from "react";
import { api, Health, Outline, SessionData } from "@/lib/api";
import { Header, MockBanner } from "@/components/Shell";
import { InfoForm, Welcome } from "@/components/Intro";
import { Conversation } from "@/components/Conversation";
import { Review } from "@/components/Review";
import { OutlineView, StrategyView } from "@/components/Results";

// 0 welcome, 1 info, 2 conversation, 3 review, 4 strategy, 5 outline  (progress shown as steps 1-5)
const KEY = "reachivy-session";

export default function Home() {
  const [step, setStep] = useState(0);
  const [s, setS] = useState<SessionData | null>(null);
  const [outline, setOutline] = useState<Outline | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState("");
  const [resume, setResume] = useState<SessionData | null>(null);

  useEffect(() => {
    api<Health>("/api/health").then((h) => { setHealth(h); if (!h.database) setDown("The backend is running but cannot reach the database. Start it with: npm run db"); })
      .catch((e) => setDown(e.message));
    const id = localStorage.getItem(KEY);
    if (id) api<SessionData>(`/api/sessions/${id}`).then(setResume).catch(() => localStorage.removeItem(KEY));
  }, []);

  const created = (x: SessionData) => { localStorage.setItem(KEY, x.id); setS(x); setStep(2); };
  const reset = () => { localStorage.removeItem(KEY); setS(null); setOutline(null); setResume(null); setStep(0); };
  const home = () => { if (step === 0 || confirm("Leave this session? Your progress is saved, and you can resume it from the start page in this browser.")) { setS(null); setOutline(null); setStep(0); } };
  const doResume = async (old: SessionData) => {
    // Always reload: the copy fetched when the page opened may be out of date.
    let x: SessionData;
    try { x = await api<SessionData>(`/api/sessions/${old.id}`); } catch (e: any) { setDown(e.message); return; }
    setDown(""); setResume(x); setS(x); setOutline(x.outline);
    setStep(x.outline ? 5 : x.strategy ? 4 : Object.values(x.answers || {}).some(Boolean) ? 3 : 2);
  };

  const mock = health?.mock_mode || s?.mock_mode;
  return (
    <>
      {mock && <MockBanner />}
      {down && <div className="bg-clay-soft px-5 py-2 text-center text-sm text-clay">{down}</div>}
      <Header step={step} onHome={home} session={step >= 2 ? s : null} />
      <main>
        {step === 0 && <Welcome onStart={() => setStep(1)} resume={resume} onResume={() => resume && doResume(resume)} onDiscard={async () => { if (resume && confirm("Delete the saved session and all of its data?")) { await api(`/api/sessions/${resume.id}`, "DELETE").catch(() => {}); reset(); } }} />}
        {step === 1 && <InfoForm onCreated={created} />}
        {step === 2 && s && <Conversation session={s} onDone={(x) => { setS(x); setStep(3); }} />}
        {step === 3 && s && <Review session={s} onBack={() => setStep(2)} onNext={(x) => { setS(x); setStep(4); }} />}
        {step === 4 && s?.strategy && <StrategyView session={s} onRegen={(strategy) => setS({ ...s, strategy, strategy_stale: false, outline: null })} onBack={() => setStep(3)} onNext={(o) => { setOutline(o); setStep(5); }} />}
        {step === 5 && s && outline && <OutlineView session={s} initial={outline} onBack={() => setStep(4)} onDelete={reset} />}
      </main>
    </>
  );
}
