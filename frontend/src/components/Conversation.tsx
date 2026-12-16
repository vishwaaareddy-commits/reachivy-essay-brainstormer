"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, Hourglass, Loader2, Mic, MicOff, PhoneOff, Send } from "lucide-react";
import { ANSWER_FIELDS, api, Coverage, Msg, SessionData } from "@/lib/api";
import { useRealtime } from "@/lib/useRealtime";
import { Err, Instructions, Ivy, IvyState } from "./Shell";

export function Conversation({ session, onDone }: { session: SessionData; onDone: (s: SessionData) => void }) {
  const [msgs, setMsgs] = useState<Msg[]>(session.messages);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  // Voice lines arrive with a server id: update in place (placeholder -> final text) or drop when content is empty.
  const add = useCallback((m: Msg) => setMsgs((p) => {
    if (m.id !== undefined && p.some((x) => x.id === m.id)) return m.content === "" ? p.filter((x) => x.id !== m.id) : p.map((x) => (x.id === m.id ? m : x));
    return m.content === "" ? p : [...p, m];
  }), []);
  const v = useRealtime(session.id, add);
  const voiceAvailable = session.voice_available;
  const [typedOnly, setTypedOnly] = useState(false);
  const [secs, setSecs] = useState(600);
  const [evidence, setEvidence] = useState<Coverage | null>(null);
  const endAt = useRef<number | null>(null);
  const studentTurns = msgs.filter((m) => m.role === "student").length;

  // 10-minute countdown, started by the first message or voice connection; wall-clock based so it never drifts.
  const started = msgs.length > 0 || v.status !== "idle";
  useEffect(() => {
    if (!started) return;
    if (endAt.current === null) endAt.current = Date.now() + 600_000;
    const t = setInterval(() => setSecs(Math.max(0, Math.ceil((endAt.current! - Date.now()) / 1000))), 500);
    return () => clearInterval(t);
  }, [started]);
  // Warm the browser cache with the Ivy animation shortly after load so connecting doesn't wait on it.
  useEffect(() => {
    if (!voiceAvailable) return;
    const t = setTimeout(() => { new Image().src = "/ivy.gif"; }, 1500);
    return () => clearTimeout(t);
  }, [voiceAvailable]);
  const timeUp = started && secs === 0;
  useEffect(() => {
    if (timeUp && v.status === "live") v.stop("The 10-minute session is over, so the voice call was ended.");
  }, [timeUp]); // eslint-disable-line react-hooks/exhaustive-deps

  // Evidence strength comes from the server's readiness check, not from how many fields have text.
  const heard = msgs.filter((m) => m.role === "student" && m.content !== "\u2026").length; // waits for voice transcripts
  useEffect(() => {
    if (studentTurns === 0) return;
    let current = true; // a slow reply for an earlier turn must not replace a newer one
    const t = setTimeout(() => {
      api<Coverage>(`/api/sessions/${session.id}/coverage`, "POST").then((r) => { if (current) setEvidence(r); }).catch(() => {});
    }, 4000);
    return () => { current = false; clearTimeout(t); };
  }, [studentTurns, heard, session.id]);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);
  useEffect(() => () => v.stop(), []); // eslint-disable-line react-hooks/exhaustive-deps

  // Typed fallback when voice is not live: backend generates the next coach turn.
  async function textTurn(first = false) {
    setBusy(true); setErr("");
    try {
      const m = await api<Msg>(`/api/sessions/${session.id}/chat`, "POST");
      add({ role: "assistant", content: m.content });
    } catch (e: any) { setErr(e.message); }
    setBusy(false);
    if (first) return;
  }
  useEffect(() => { if (!voiceAvailable && msgs.length === 0) textTurn(true); }, []); // eslint-disable-line

  function chooseTyping() {
    setTypedOnly(true);
    if (v.status === "live") v.stop();
    if (msgs.length === 0) textTurn(true); // coach opens the typed conversation
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const t = text.trim();
    if (!t) return;
    setText("");
    if (v.status === "live") { v.sendText(t); return; }
    try {
      await api(`/api/sessions/${session.id}/messages`, "POST", { role: "student", content: t });
      add({ role: "student", content: t });
      await textTurn();
    } catch (e: any) { setErr(e.message); }
  }

  async function finish() {
    v.stop(); setBusy(true); setErr("");
    try { await v.flush(); onDone(await api<SessionData>(`/api/sessions/${session.id}/extract`, "POST")); }
    catch (e: any) { setErr(e.message); setBusy(false); }
  }

  const live = v.status === "live";
  const ivy: IvyState =
    v.status === "connecting" ? "connecting" :
    live ? (v.muted ? "idle" : v.activity === "speaking" ? "speaking" : v.activity === "listening" ? "listening" : "idle") : "off";
  const statusLabel =
    v.status === "connecting" ? "Connecting…" :
    live ? (v.muted ? "Microphone muted" : v.activity === "speaking" ? "Ivy is speaking" : v.activity === "listening" ? "Listening to you" : "Connected, go ahead and speak") :
    v.status === "ended" ? "Disconnected" : v.status === "error" ? "Voice unavailable" :
    typedOnly ? "Typing mode" : voiceAvailable ? "Voice is off" : session.mock_mode ? "Voice unavailable (mock mode)" : "Typed conversation (voice not enabled)";
  const mm = String(Math.floor(secs / 60)).padStart(2, "0"), ss = String(secs % 60).padStart(2, "0");
  const levels = ANSWER_FIELDS.map(([k, label]) => ({ label, level: evidence?.categories[k] ?? "missing" }));
  const count = (l: string) => levels.filter((x) => x.level === l).length;
  const evidenceText = evidence?.ready
    ? "Enough evidence for a strategy"
    : `Evidence: ${count("ready")} strong, ${count("thin")} partial${evidence?.next_gap ? ` · next: ${evidence.next_gap.toLowerCase()}` : ""}`;
  const canVoice = voiceAvailable && !typedOnly;

  return (
    <section className="mx-auto max-w-4xl space-y-4 px-4 py-6">
      <Instructions lines={[
        "This is a short, focused voice session with Ivy (about 10 minutes). You can also type your answers.",
        "Ivy asks one question at a time to uncover your experiences, values, skills and goals. Only your own details are used.",
        "When you have shared enough, press Preview Answers to review what Ivy captured and build your essay structure.",
      ]} />

      <div className="grad-panel shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3.5">
          <h2 className="text-sm font-semibold">Information Capture</h2>
          <span className="flex items-center gap-2 text-xs text-muted">
            <span className="flex gap-0.5" aria-hidden="true">
              {levels.map((x) => <span key={x.label} title={`${x.label}: ${x.level === "ready" ? "strong" : x.level === "thin" ? "partial" : "not yet"}`} className={`h-2 w-3 rounded-sm ${x.level === "ready" ? "bg-pine" : x.level === "thin" ? "bg-clay/50" : "bg-line"}`} />)}
            </span>
            <span className={evidence?.ready ? "font-semibold text-pine" : ""}>{evidenceText}</span>
          </span>
          <span className={`flex items-center gap-1.5 text-xs ${timeUp ? "font-semibold text-clay" : secs <= 60 && started ? "text-clay" : "text-ink/70"}`} aria-label="Time remaining"><Hourglass size={13} /> {mm}:{ss} mins</span>
        </div>

        {timeUp && <p className="border-b border-clay/30 bg-clay-soft px-5 py-2 text-xs text-clay">Time&rsquo;s up. You can keep typing, but this is a good moment to press Preview Answers.</p>}
        <div className="flex flex-wrap items-center gap-4 border-b border-line bg-pine-soft/40 px-5 py-3">
          <Ivy state={ivy} size={72} />
          <div className="min-w-[8rem] flex-1">
            <p className="text-sm font-semibold">{statusLabel}</p>
            <p className="text-xs text-muted">Brainstorming for {session.college}</p>
            {live && (
              <div className="mt-1.5 flex items-center gap-2" title="Your microphone level">
                <Mic size={11} className="text-muted" />
                <div className="h-1.5 w-28 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-cyan transition-[width] duration-100" style={{ width: `${Math.min(100, Math.round(v.level * 140))}%` }} /></div>
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {canVoice && (v.status === "idle" || v.status === "ended" || v.status === "error") && (
              <button className="btn-primary !py-2" onClick={() => { setTypedOnly(false); v.start(); }}><Mic size={15} /> {v.status === "idle" ? "Start voice" : "Reconnect"}</button>
            )}
            {v.status === "connecting" && <button className="btn-ghost !py-2" disabled><Loader2 size={15} className="animate-spin" /> Connecting</button>}
            {live && (
              <>
                <button className="btn-ghost !py-2" onClick={() => v.commitTurn()} disabled={v.muted} title="Press if Ivy hasn't noticed you finished">I&rsquo;m done speaking</button>
                <button className="btn-ghost !py-2" onClick={v.toggleMute}>{v.muted ? <><Mic size={15} /> Unmute</> : <><MicOff size={15} /> Mute</>}</button>
                <button className="btn-ghost !py-2" onClick={() => v.stop()}><PhoneOff size={15} /> End</button>
              </>
            )}
            {canVoice && !live && v.status !== "connecting" && <button className="btn-ghost !py-2" onClick={chooseTyping}>Type instead</button>}
            {voiceAvailable && typedOnly && <button className="btn-ghost !py-2" onClick={() => setTypedOnly(false)}><Mic size={15} /> Use voice</button>}
          </div>
          <div className="basis-full empty:hidden">
            <Err msg={v.error} />
            {v.notice && <p className="mt-2 rounded-xl bg-pine-soft px-4 py-2 text-sm text-pine">{v.notice}</p>}
            {v.error && canVoice && <p className="mt-1 text-xs text-muted">Typing still works: use the box below.</p>}
          </div>
        </div>

        <div className="h-[46vh] min-h-[280px] space-y-4 overflow-y-auto px-5 py-5">
          {msgs.length === 0 && (
            <p className="py-10 text-center text-sm text-muted">
              {voiceAvailable ? "Press “Start voice” and allow microphone access, or choose “Type instead”." : "Starting…"}
            </p>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={`flex items-start gap-3 ${m.role === "student" ? "justify-end" : ""}`}>
              {m.role === "assistant" && (
                // eslint-disable-next-line @next/next/no-img-element
                <img src="/ivy-static.png" alt="Ivy" width={32} height={32} className="mt-0.5 h-8 w-8 shrink-0 rounded-full" />
              )}
              <div className={`max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${m.role === "student" ? "bg-bubble text-ink" : "text-ink"}`}>{m.content}</div>
              {m.role === "student" && (
                <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full bg-pine text-xs font-semibold text-white">{(session.student_name || "A").trim().charAt(0).toUpperCase()}</span>
              )}
            </div>
          ))}
          {busy && <p className="pl-11 text-xs text-muted">Ivy is thinking…</p>}
          <div ref={endRef} />
        </div>

        <form onSubmit={send} className="border-t border-line p-3">
          <Err msg={err} />
          <div className="flex items-center gap-2">
            <input className="field" value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} placeholder="Write your response here…" />
            {canVoice && (
              <button type="button" aria-label={live ? (v.muted ? "Unmute microphone" : "Mute microphone") : "Start voice"}
                onClick={() => (live ? v.toggleMute() : v.status !== "connecting" && v.start())}
                className={`grid h-11 w-11 shrink-0 place-items-center rounded-full border ${live && !v.muted ? "border-clay bg-clay-soft text-clay" : "border-line text-muted"}`}>
                {live && !v.muted ? <Mic size={17} /> : <MicOff size={17} />}
              </button>
            )}
            <button className="btn-primary !px-4" disabled={!text.trim() || busy} aria-label="Send"><Send size={16} /></button>
          </div>
        </form>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-3">
        {studentTurns < 2 && <p className="text-xs text-muted">Share a few answers first.</p>}
        <button className="btn-primary" onClick={finish} disabled={busy || studentTurns < 2}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <>Preview Answers <ArrowRight size={16} /></>}
        </button>
      </div>
    </section>
  );
}
