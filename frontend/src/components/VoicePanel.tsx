"use client";
import { Loader2, Mic, MicOff, PhoneOff, RefreshCw } from "lucide-react";
import type { useRealtime } from "@/lib/useRealtime";
import { Err, IvyAvatar } from "./Shell";

type Voice = ReturnType<typeof useRealtime>;
const BARS = [0.45, 0.7, 1, 0.8, 0.55, 0.9, 0.65, 0.4, 0.75, 0.5, 0.85, 0.6, 0.45, 0.7];

/** The voice side of the interview: Ivy, a simple level/speech visual, connection and turn state, and call controls. */
export function VoicePanel({ v, available, mock, busy, unavailableNote = "", blocked = false, onRecheck, rechecking = false }: {
  v: Voice; available: boolean; mock: boolean; busy: boolean; unavailableNote?: string;
  /** Voice is set up but the voice service refused or is busy right now: offer to check again later. */
  blocked?: boolean; onRecheck?: () => void; rechecking?: boolean;
}) {
  const live = v.status === "live", connecting = v.status === "connecting";
  const mode = !available ? "unavailable" : connecting ? "connecting" : !live ? "off" : v.muted ? "muted" : v.activity;
  const title = {
    unavailable: blocked ? "Voice temporarily unavailable" : "Voice unavailable", connecting: "Connecting…", off: v.status === "ended" ? "Voice disconnected" : v.status === "error" ? "Voice error" : "Talk with Ivy",
    muted: "Microphone muted", idle: "Your turn", listening: "Listening…", thinking: "Ivy is thinking…", speaking: "Ivy is speaking",
  }[mode];
  const hint = {
    unavailable: unavailableNote || (mock ? "Mock mode has no voice. Type your answers in the chat." : "No voice service is configured. Type your answers in the chat."),
    connecting: "Allow microphone access if your browser asks.",
    off: busy ? "One moment, Ivy is replying." : "Speak with Ivy as you would with a counsellor. Your chat history comes with you.",
    muted: "Tap the microphone to unmute.",
    idle: "Ivy is listening. Answer out loud, or type it. Pauses to think are fine.",
    listening: "Keep going. Ivy replies when you finish.",
    thinking: "Got your answer. Working out what to say next.",
    speaking: "Start talking to interrupt.",
  }[mode];
  const connection = live ? "Live" : connecting ? "Connecting" : blocked ? "Unavailable" : v.status === "error" ? "Problem" : "Offline";
  // The bars follow the microphone while the student talks, and move gently on their own while Ivy speaks.
  const animated = mode === "speaking" || mode === "thinking";
  const active = live && !v.muted;

  return (
    <div className="card overflow-hidden">
      <div className="flex items-center justify-between border-b border-line px-5 py-3">
        <span className="font-serif text-lg font-bold text-deep">Voice session</span>
        <span className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${live ? "bg-ok-soft text-ok" : v.status === "error" ? "bg-warn-soft text-warn" : "bg-mist text-muted"}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${live ? "animate-pulse bg-ok" : connecting ? "animate-pulse bg-gold" : v.status === "error" ? "bg-warn" : "bg-muted/50"}`} /> {connection}
        </span>
      </div>

      <div className="flex items-center gap-5 px-5 py-5 lg:flex-col lg:gap-4 lg:py-6 lg:text-center">
        <div className="relative grid h-20 w-20 shrink-0 place-items-center lg:h-32 lg:w-32">
          {(mode === "speaking" || mode === "listening") && <span className="absolute inset-0 animate-breathe rounded-full bg-gold/30" />}
          {(mode === "connecting" || mode === "thinking") && <span className="absolute inset-0 animate-spin rounded-full border-2 border-transparent border-t-gold" />}
          <span className="absolute inset-1.5 rounded-full border border-gold/50 bg-gold-soft/50" />
          <button
            type="button"
            disabled={!available || connecting || (!live && busy)}
            onClick={() => (live ? v.toggleMute() : v.start())}
            aria-label={live ? (v.muted ? "Unmute microphone" : "Mute microphone") : "Start voice"}
            className={`relative grid h-14 w-14 place-items-center rounded-full text-white shadow-lift ring-4 ring-cream transition hover:bg-brand-dark disabled:opacity-50 lg:h-20 lg:w-20 ${v.muted ? "bg-muted" : "bg-brand"}`}
          >
            {connecting ? <Loader2 className="animate-spin" /> : mode === "speaking" ? (
              <span className="flex h-6 items-center gap-1" aria-hidden>
                {[0, 1, 2, 3, 4].map((i) => <span key={i} className="h-full w-1 animate-wave rounded-full bg-gold" style={{ animationDelay: `${i * 0.12}s` }} />)}
              </span>
            ) : v.muted || !available ? <MicOff className="lg:h-7 lg:w-7" /> : <Mic className="lg:h-7 lg:w-7" />}
          </button>
        </div>

        <div className="min-w-0 flex-1" aria-live="polite">
          <p className="flex items-center gap-2 font-serif text-xl font-bold text-deep lg:justify-center">{mode === "speaking" && <IvyAvatar size={24} />}{title}</p>
          <p className="mt-1 text-xs leading-relaxed text-muted">{hint}</p>
          <div className="mt-3 flex h-7 items-center gap-[3px] lg:justify-center" aria-hidden title={active ? "Your microphone level" : undefined}>
            {BARS.map((b, i) => {
              const h = animated ? 1 : active ? Math.max(0.12, Math.min(1, v.level * 1.6 * b + 0.08)) : 0.12;
              return (
                <span key={i}
                  className={`w-[3px] rounded-full ${mode === "speaking" ? "bg-gold" : active ? "bg-brand" : "bg-line"} ${animated ? "animate-wave" : "transition-[height] duration-100"}`}
                  style={{ height: `${Math.round(h * 100)}%`, animationDelay: animated ? `${i * 0.08}s` : undefined }} />
              );
            })}
          </div>
        </div>
      </div>

      {available && (
        <div className="flex flex-wrap justify-center gap-2 border-t border-line bg-mist/40 px-5 py-3 empty:hidden">
          {!live && !connecting && <button className="btn-primary btn-sm" onClick={() => v.start()} disabled={busy}><Mic size={14} /> {v.status === "idle" ? "Start voice" : "Reconnect"}</button>}
          {live && (
            <>
              <button className="btn-ghost btn-sm" onClick={() => v.commitTurn()} disabled={v.muted} title="Press if Ivy hasn't noticed you finished">I&rsquo;m done speaking</button>
              <button className="btn-ghost btn-sm" onClick={v.toggleMute}>{v.muted ? <><Mic size={14} /> Unmute</> : <><MicOff size={14} /> Mute</>}</button>
              <button className="btn-ghost btn-sm hover:!border-warn/40 hover:!bg-warn-soft hover:!text-warn" onClick={() => v.stop()}><PhoneOff size={14} /> Stop voice</button>
            </>
          )}
        </div>
      )}
      {blocked && onRecheck && (
        <div className="flex flex-wrap items-center justify-center gap-2 border-t border-line bg-mist/40 px-5 py-3">
          <button className="btn-ghost btn-sm" onClick={onRecheck} disabled={rechecking}>
            <RefreshCw size={13} className={rechecking ? "animate-spin" : ""} /> {rechecking ? "Checking…" : "Check voice again"}
          </button>
        </div>
      )}
      {!blocked && (v.error || v.notice) && (
        <div className="px-4 pb-4">
          <Err msg={v.error} />
          {v.notice && <p className="mt-3 rounded-lg bg-gold-soft px-3 py-2 text-xs text-ink">{v.notice}</p>}
          {v.error && <p className="mt-1.5 text-xs text-muted">Typing still works, and nothing you said is lost.</p>}
        </div>
      )}
    </div>
  );
}
