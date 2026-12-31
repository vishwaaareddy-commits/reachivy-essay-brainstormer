"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, CheckCircle2, Clock, Keyboard, Lightbulb, Loader2, Mic, RefreshCw, Send, Square } from "lucide-react";
import { api, Msg, Prefs, SessionData, Suggestions, VoiceState } from "@/lib/api";
import { useRealtime } from "@/lib/useRealtime";
import { Err, IvyAvatar } from "./Shell";
import { VoicePanel } from "./VoicePanel";
import { PrefsPicker, usePrefOptions } from "./PrefsPicker";

const TARGET = 10; // answers the progress bar is measured against (the interview may finish sooner)
const DISCOVERY = 5; // the first half gets to know the student; the second explores career and future (mirrors the backend)
const AUTO_MOVE_S = 5;
// Before the first answer there is nothing to personalise from, so these are general openings to explore.
const STARTERS = ["A memorable experience", "A challenge I overcame", "Something I learned", "A moment that changed my thinking", "An experience that shaped my interests"];

type Explored = { after: number; idea: string };

/** Stage 2: the interview. Chat and voice are two views of one session: one history, one Ivy. */
export function Interview({ session, onDone }: { session: SessionData; onDone: (s: SessionData) => void }) {
  const [msgs, setMsgs] = useState<Msg[]>(session.messages);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [moving, setMoving] = useState(false);
  const [err, setErr] = useState("");
  const [complete, setComplete] = useState<string | null>(session.interview?.complete ? session.interview.reason || "enough_information" : null);
  const [sugg, setSugg] = useState<Suggestions | null>(null);
  const [thinkingUp, setThinkingUp] = useState(false);
  const [explored, setExplored] = useState<Explored[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [countdown, setCountdown] = useState<number | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const startedAt = useRef<number | null>(null);
  const greeted = useRef(false);

  // Voice lines arrive with a server id: update in place (placeholder -> final text) or drop when content is empty.
  const add = useCallback((m: Msg) => setMsgs((p) => {
    if (m.id !== undefined && p.some((x) => x.id === m.id)) return m.content === "" ? p.filter((x) => x.id !== m.id) : p.map((x) => (x.id === m.id ? m : x));
    return m.content === "" ? p : [...p, m];
  }), []);
  const v = useRealtime(session.id, add, (reason) => setComplete((c) => c ?? reason));
  const live = v.status === "live", connecting = v.status === "connecting";
  const [prefs, setPrefs] = useState<Prefs>(session.preferences ?? { language: "en", voice: "marin" });
  const opts = usePrefOptions();
  const langOpt = opts?.languages.find((l) => l.code === prefs.language);
  // Voice refused or busy (from the server's status, or from a failed start): show it as unavailable, keep typing.
  const block = v.blocked;
  const voiceOk = session.voice_available && langOpt?.voice !== "text" && !block;
  const [rechecking, setRechecking] = useState(false);
  const applyStatus = useCallback((st?: VoiceState) => {
    if (st?.state === "unavailable") v.setBlocked({ code: st.code, message: st.message, until: Date.now() + st.retry_after * 1000 });
    else v.setBlocked(null);
  }, [v.setBlocked]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (session.voice_status) applyStatus(session.voice_status); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  /** Asks our server whether voice can be tried again. This never contacts the voice provider itself. */
  async function recheckVoice() {
    setRechecking(true);
    try { applyStatus(await api<VoiceState>("/api/voice/status")); } catch {}
    setRechecking(false);
  }

  /** Change language or voice mid-interview. History and answers stay; the next reply uses the new choice. */
  async function changePrefs(p: Partial<Prefs>) {
    const next = { ...prefs, ...p };
    setPrefs(next); setErr("");
    try { await api(`/api/sessions/${session.id}/preferences`, "PATCH", p); }
    catch (e: any) { setErr(e.message); return; }
    if (!(live || connecting)) return;
    const lo = opts?.languages.find((l) => l.code === next.language);
    if (p.language && lo?.voice === "text") { v.stop(`Voice isn't available in ${lo.name}. Keep going by typing; Ivy will reply in ${lo.name}.`); return; }
    if (p.voice) { v.stop(); await v.flush(); v.start(); return; } // the provider fixes the voice per call: reconnect, same conversation
    if (p.language) v.sendPrefs(); // language changes apply live, without hanging up
  }

  const answers = msgs.filter((m) => m.role === "student" && m.content !== "\u2026").length;
  const questionAt = msgs.map((m) => m.role).lastIndexOf("assistant");
  const started = msgs.length > 0 || v.status !== "idle";
  const waiting = busy || (live && v.activity === "thinking");
  // A typed answer whose reply failed to arrive: offer to ask Ivy again instead of leaving the student stuck.
  const unanswered = !live && !connecting && !busy && !complete && msgs.length > 0 && msgs[msgs.length - 1].role === "student";

  useEffect(() => {
    if (!started || complete) return;
    if (startedAt.current === null) startedAt.current = Date.now();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - startedAt.current!) / 1000)), 1000);
    return () => clearInterval(t);
  }, [started, complete]);

  // Scroll the chat itself, never the whole page.
  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" }); }, [msgs, waiting, explored, complete]);
  useEffect(() => () => v.stop(), []); // eslint-disable-line react-hooks/exhaustive-deps

  // Once complete, let Ivy finish saying goodbye, hang up, then move on to the analysis by itself.
  useEffect(() => {
    if (!complete || v.status !== "live" || v.activity === "speaking") return;
    const t = setTimeout(() => v.stop(), 1500);
    return () => clearTimeout(t);
  }, [complete, v.status, v.activity]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (complete && !live && !connecting && countdown === null) setCountdown(AUTO_MOVE_S);
  }, [complete, live, connecting, countdown]);
  useEffect(() => {
    if (countdown === null || moving) return;
    if (countdown <= 0) { if (!err) proceed(); return; }
    const t = setTimeout(() => setCountdown(countdown - 1), 1000);
    return () => clearTimeout(t);
  }, [countdown, moving]); // eslint-disable-line react-hooks/exhaustive-deps

  // Ideas for the latest answer. Cleared as soon as a new answer arrives; never saved as facts.
  async function loadIdeas() {
    setThinkingUp(true);
    try {
      const r = await api<Suggestions>(`/api/sessions/${session.id}/suggest`, "POST");
      setSugg(r.options.length || r.detail_tip ? r : null);
    } catch { setSugg(null); }
    setThinkingUp(false);
  }
  useEffect(() => {
    setSugg(null);
    if (answers === 0 || complete) return;
    const t = setTimeout(loadIdeas, 1200);
    return () => clearTimeout(t);
  }, [answers, complete]); // eslint-disable-line react-hooks/exhaustive-deps

  // Text turns: the backend produces Ivy's next question, or closes the interview.
  async function coachTurn(focus?: string) {
    setBusy(true); setErr("");
    try {
      const m = await api<Msg>(`/api/sessions/${session.id}/chat`, "POST", focus ? { focus } : undefined);
      add({ id: m.id, role: "assistant", content: m.content });
      if (m.complete) setComplete(m.reason || "enough_information");
    } catch (e: any) { setErr(e.message); }
    setBusy(false);
  }
  useEffect(() => {
    const noVoice = !session.voice_available || session.voice_status?.state === "unavailable";
    if (noVoice && session.messages.length === 0 && !complete && !greeted.current) { greeted.current = true; coachTurn(); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // Voice was refused before anything was said: begin the typed conversation instead of leaving an empty chat.
  useEffect(() => {
    if (block && msgs.length === 0 && !busy && !complete && !greeted.current) { greeted.current = true; coachTurn(); }
  }, [block]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    const t = text.trim();
    if (!t || busy || connecting || complete) return;
    setText("");
    if (live) { if (!v.sendText(t)) setText(t); return; }
    setBusy(true); setErr("");
    try {
      await v.flush(); // let a just-ended call save its last lines first, so the order is right
      const m = await api<Msg>(`/api/sessions/${session.id}/messages`, "POST", { role: "student", content: t });
      add({ id: m.id, role: "student", content: t });
    } catch (e: any) { setErr(e.message); setText(t); setBusy(false); return; }
    await coachTurn();
  }

  /** An idea chip steers Ivy's next question. It is not recorded as something the student said. */
  async function explore(idea: string) {
    if (busy || connecting || complete) return;
    setSugg(null);
    setExplored((p) => [...p, { after: msgs.length, idea }]);
    if (live) v.sendFocus(idea);
    else await coachTurn(idea);
  }

  /** Move on to the analysis: stop the call, wait for the last transcripts, mark the interview finished. */
  async function proceed() {
    v.stop(); setMoving(true); setErr("");
    try {
      await v.flush();
      onDone(await api<SessionData>(`/api/sessions/${session.id}/interview/finish`, "POST", { reason: complete || "student_request" }));
    } catch (e: any) { setErr(e.message); setMoving(false); setCountdown(null); }
  }

  const clock = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;
  const pct = complete ? 100 : Math.min(96, Math.round((answers / TARGET) * 100));
  const chips = answers === 0 ? (msgs.length > 0 ? STARTERS : []) : sugg?.options ?? [];
  const status = complete ? "Interview complete" : live ? (v.activity === "speaking" ? "Speaking…" : v.activity === "listening" ? "Listening…" : "On a voice call") : waiting ? "Thinking…" : "Online";

  return (
    <section className="shell grid gap-5 py-5 lg:grid-cols-[minmax(0,1fr)_360px] lg:grid-rows-[auto_1fr]">
      {/* desktop: chat on the left, voice and progress beside it. Mobile: voice, chat, then progress. */}
      <div className="lg:col-start-2 lg:row-start-1">
        <VoicePanel v={v} available={voiceOk} mock={session.mock_mode} busy={busy || !!complete}
          unavailableNote={block ? block.message : session.voice_available && langOpt?.voice === "text" ? langOpt.note : ""}
          blocked={!!block && session.voice_available && langOpt?.voice !== "text"} onRecheck={recheckVoice} rechecking={rechecking} />
      </div>
      <div className="order-last self-start lg:order-none lg:col-start-2 lg:row-start-2">
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <span className="font-serif text-lg font-bold text-deep">Interview progress</span>
            <span className="pill bg-brand-soft text-brand">{complete ? "Complete" : answers === 0 ? "Not started" : answers < DISCOVERY ? "Getting to know you" : "Career & future"}</span>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-mist px-3 py-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-muted">Answers</p>
              <p className="mt-0.5 font-serif text-2xl font-semibold text-deep">{answers}<span className="text-sm font-sans font-medium text-muted"> shared</span></p>
            </div>
            <div className="rounded-xl bg-mist px-3 py-2.5">
              <p className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-muted"><Clock size={11} /> Time</p>
              <p className="mt-0.5 font-serif text-2xl font-semibold tabular-nums text-deep">{clock}<span className="text-sm font-sans font-medium text-muted"> / 8–10 min</span></p>
            </div>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-mist" role="progressbar" aria-label="Interview progress" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full rounded-full bg-brand transition-[width] duration-700" style={{ width: `${pct}%` }} />
          </div>
          <div className="mt-4 flex items-center justify-between gap-3">
            <p className="hidden text-xs leading-relaxed text-muted lg:block">Say <b className="text-ink">&ldquo;let&rsquo;s finish&rdquo;</b> whenever you&rsquo;ve said enough.</p>
            <button className="btn-ghost btn-sm shrink-0" onClick={proceed} disabled={moving || answers < 1} title="Stop here; Ivy will analyse what you've shared"><Square size={11} /> End interview</button>
          </div>
          <p className="mt-3 hidden rounded-xl border border-dashed border-line px-3 py-2 text-xs leading-relaxed text-muted lg:block">There are no wrong answers, and &ldquo;I&rsquo;m not sure&rdquo; is a fine place to start.</p>
        </div>
      </div>

      {/* chat */}
      <div className="card flex h-[calc(100dvh-6.5rem)] min-h-[560px] flex-col overflow-hidden lg:col-start-1 lg:row-span-2 lg:row-start-1">
        <div className="flex items-center gap-3 border-b border-line bg-cream px-5 py-3.5">
          <IvyAvatar size={40} online={!complete} />
          <div className="min-w-0 flex-1">
            <h1 className="flex items-center gap-2 font-serif text-xl font-bold text-deep">Ivy <span className="pill border border-gold/40 bg-gold-soft font-sans text-gold-dark">Essay counsellor</span></h1>
            <p className="truncate text-xs text-muted">{status} · voice and text share this conversation</p>
          </div>
          {voiceOk && !complete && started && (
            <div className="hidden shrink-0 rounded-xl bg-mist p-1 sm:flex" role="group" aria-label="Answer by voice or by typing">
              <button type="button" aria-pressed={live || connecting} onClick={() => { if (!live && !connecting) v.start(); }} disabled={busy && !live}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${live || connecting ? "bg-white text-brand shadow-soft" : "text-muted hover:text-ink"}`}>
                <Mic size={13} /> Voice
              </button>
              <button type="button" aria-pressed={!live && !connecting} onClick={() => { if (live || connecting) { v.stop(); inputRef.current?.focus(); } }}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${!live && !connecting ? "bg-white text-brand shadow-soft" : "text-muted hover:text-ink"}`}>
                <Keyboard size={13} /> Type
              </button>
            </div>
          )}
        </div>

        {!complete && (
          <div className="border-b border-line bg-mist/50 px-5 py-2">
            <PrefsPicker compact value={prefs} onChange={changePrefs} voiceEnabled={session.voice_available} disabled={busy || connecting} />
          </div>
        )}

        <div ref={logRef} className="flex-1 space-y-5 overflow-y-auto bg-paper/70 px-4 py-6 sm:px-6" role="log" aria-live="polite" aria-label="Conversation with Ivy">
          {msgs.length === 0 && !waiting && (
            <div className="mx-auto max-w-lg animate-rise py-10 text-center">
              <span className="relative mx-auto block w-fit">
                <IvyAvatar size={76} />
              </span>
              <h2 className="display mt-5 text-3xl">Ready when you are{session.student_name ? `, ${session.student_name.split(" ")[0]}` : ""}</h2>
              <p className="mx-auto mt-2 max-w-sm text-sm leading-relaxed text-muted">How would you like to begin? You can switch between speaking and typing at any time.</p>
              <div className="mt-6 grid gap-3 sm:grid-cols-2">
                {voiceOk && (
                  <button className="group rounded-xl border border-brand/40 bg-cream p-4 text-left shadow-card transition hover:border-brand hover:bg-brand-soft/50 disabled:opacity-50" onClick={() => v.start()} disabled={connecting || busy}>
                    <span className="icon-tile h-10 w-10 rounded-full bg-brand text-white"><Mic size={18} /></span>
                    <b className="mt-3 block text-sm">Start with voice</b>
                    <span className="text-xs text-muted">Talk naturally; Ivy listens and replies aloud.</span>
                  </button>
                )}
                <button className={`group rounded-xl border border-line bg-cream p-4 text-left shadow-card transition hover:border-gold/60 hover:bg-gold-soft/40 disabled:opacity-50 ${voiceOk ? "" : "sm:col-span-2"}`} onClick={() => { v.stop(); coachTurn(); }} disabled={busy || connecting}>
                  <span className="icon-tile h-10 w-10 rounded-full bg-gold-soft text-gold-dark"><Keyboard size={18} /></span>
                  <b className="mt-3 block text-sm">Start by typing</b>
                  <span className="text-xs text-muted">Write your answers at your own pace.</span>
                </button>
              </div>
            </div>
          )}
          {msgs.map((m, i) => {
            const mine = m.role === "student", current = i === questionAt && !complete;
            return (
              <div key={m.id ?? `l${i}`}>
                {explored.filter((x) => x.after === i).map((x, j) => <IdeaMark key={j} idea={x.idea} />)}
                <div className={`flex animate-rise items-end gap-2.5 ${mine ? "justify-end" : ""}`}>
                  {!mine && <IvyAvatar size={30} />}
                  <div className={`max-w-[80%] whitespace-pre-line rounded-2xl px-4 py-3 text-[14.5px] leading-relaxed ${mine
                    ? "rounded-br-md bg-brand text-white shadow-soft"
                    : current ? "rounded-bl-md border border-gold/40 border-l-[3px] border-l-gold bg-cream text-ink shadow-card" : "rounded-bl-md border border-line bg-cream text-ink"}`}>
                    {current && <span className="kicker mb-1 flex items-center gap-1.5"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-violet" />Current question</span>}
                    {m.content === "\u2026" ? <span className="opacity-80">Transcribing your answer…</span> : m.content}
                  </div>
                </div>
              </div>
            );
          })}
          {explored.filter((x) => x.after >= msgs.length).map((x, j) => <IdeaMark key={j} idea={x.idea} />)}
          {waiting && (
            <div className="flex items-end gap-2.5" aria-label="Ivy is thinking">
              <IvyAvatar size={30} />
              <div className="flex items-center gap-1 rounded-2xl rounded-bl-md border border-line bg-cream px-4 py-4">
                {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-violet" style={{ animationDelay: `${i * 0.15}s` }} />)}
              </div>
            </div>
          )}
          {complete && (
            <div className="mx-auto max-w-md animate-rise rounded-xl border border-ok/25 bg-cream p-6 text-center shadow-card">
              <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-ok-soft"><CheckCircle2 className="text-ok" size={26} /></span>
              <h2 className="display mt-3 text-2xl">Interview complete</h2>
              <p className="mt-1 text-sm text-ink/70">
                {complete === "student_request" ? "You asked to finish, so we stopped here." : "Ivy has enough to work with."}{" "}
                {countdown !== null && !moving && !err ? `Opening your analysis in ${countdown}…` : moving ? "Opening your analysis…" : ""}
              </p>
              <button className="btn-primary mt-5" onClick={proceed} disabled={moving}>
                {moving ? <Loader2 size={16} className="animate-spin" /> : <>Analyse my interview <ArrowRight size={16} /></>}
              </button>
            </div>
          )}
        </div>

        {!complete && (
          <div className="border-t border-line bg-cream px-4 pb-4 pt-3 sm:px-5">
            {(chips.length > 0 || thinkingUp || answers > 0) && (
              <div className="mb-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="flex items-center gap-1.5 text-xs font-semibold text-gold-dark">
                    <span className="icon-tile h-5 w-5 rounded-md bg-violet-soft"><Lightbulb size={12} /></span>
                    {answers === 0 ? "Not sure where to start? Explore one" : sugg?.unsure ? "Stuck? One of these might help" : sugg?.lead || "Ideas to explore"}
                  </p>
                  {answers > 0 && (
                    <button type="button" className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold text-muted hover:bg-mist hover:text-brand" onClick={loadIdeas} disabled={thinkingUp}>
                      <RefreshCw size={11} className={thinkingUp ? "animate-spin" : ""} /> {thinkingUp ? "Thinking of ideas…" : "New ideas"}
                    </button>
                  )}
                </div>
                {thinkingUp && chips.length === 0 && (
                  <div className="mt-2 flex gap-2" aria-hidden>{[110, 150, 90].map((w) => <span key={w} className="h-8 animate-pulse rounded-full bg-mist" style={{ width: w }} />)}</div>
                )}
                {chips.length > 0 && (
                  <div className="mt-2 flex gap-2 overflow-x-auto pb-1 sm:flex-wrap sm:overflow-visible">
                    {chips.map((o) => <button key={o} type="button" className="chip shrink-0" onClick={() => explore(o)} disabled={busy || connecting}><span aria-hidden className="mr-1 font-serif text-base leading-none text-gold">&ldquo;</span>{o}</button>)}
                  </div>
                )}
                {answers > 0 && sugg?.detail_tip && <p className="mt-1.5 text-[11.5px] text-muted"><b className="text-ink/80">A detail that would help:</b> {sugg.detail_tip}</p>}
              </div>
            )}
            <Err msg={err} />
            {unanswered && (
              <button type="button" className="btn-ghost btn-sm my-2" onClick={() => coachTurn()}><RefreshCw size={13} /> Ask Ivy to reply</button>
            )}
            <form onSubmit={send} className="mt-1 flex items-end gap-2 rounded-xl border border-line bg-white p-1.5 shadow-soft transition focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/10">
              <textarea
                ref={inputRef} rows={2} className="min-h-[52px] w-full resize-none bg-transparent px-3 py-2 text-sm outline-none placeholder:text-muted/70" value={text} maxLength={4000} aria-label="Your answer"
                placeholder={live ? "Speak, or type here…" : "Type your answer…  (Enter to send, Shift+Enter for a new line)"}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
              />
              <button className="btn-primary h-11 shrink-0 !px-4" aria-label="Send" disabled={!text.trim() || busy || connecting}><Send size={16} /><span className="hidden sm:inline">Send</span></button>
            </form>
          </div>
        )}
        {complete && <div className="px-4 pb-3"><Err msg={err} /></div>}
      </div>
    </section>
  );
}

function IdeaMark({ idea }: { idea: string }) {
  return <p className="mb-4 text-center text-[11px] text-muted"><span className="inline-flex items-center gap-1.5 rounded-full border border-gold/30 bg-gold-soft px-3 py-1"><Lightbulb size={11} className="text-gold-dark" /> Exploring an idea: <b className="font-semibold text-gold-dark">{idea}</b></span></p>;
}