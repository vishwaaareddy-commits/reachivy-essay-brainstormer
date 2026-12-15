"use client";
import { useState } from "react";
import { Bell, ChevronDown, Volume2, VolumeX } from "lucide-react";
import type { SessionData } from "@/lib/api";

export const STEPS = ["Your details", "Conversation", "Review", "Strategy", "Outline"];

export function Header({ step, onHome, session }: { step: number; onHome: () => void; session?: SessionData | null }) {
  const initial = (session?.student_name || "S").trim().charAt(0).toUpperCase();
  return (
    <header className="sticky top-0 z-10 border-b border-line bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
        <button onClick={onHome} className="flex items-center gap-1 text-left" aria-label="Home">
          <span className="text-xl font-semibold tracking-tight text-ink">hello<span className="bg-gradient-to-r from-[#2F5BEA] via-[#8A3FFC] to-[#10C7C0] bg-clip-text text-transparent">ivy</span></span>
        </button>
        <h1 className="text-base font-semibold md:text-lg">New Essay Brainstorming</h1>
        {session && (
          <>
            <span className="max-w-[40vw] truncate text-xs text-ink/80 md:text-sm">{session.college}, Essay 1</span>
            <span className="rounded-full border border-violet px-2 py-0.5 text-[11px] font-semibold text-violet">{session.word_limit} words</span>
          </>
        )}
        <div className="ml-auto flex items-center gap-3">
          <button className="grid h-8 w-8 place-items-center rounded-full border border-line text-muted" aria-label="Notifications"><Bell size={15} /></button>
          <span className="flex items-center gap-1 text-muted">
            <span className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-[#FF4FA3] to-[#8A3FFC] text-xs font-semibold text-white">{initial}</span>
            <ChevronDown size={14} />
          </span>
        </div>
      </div>
      {step >= 1 && (
        <ol className="mx-auto flex max-w-5xl items-center gap-2 overflow-x-auto px-4 pb-2 text-[11px]">
          {STEPS.map((t, i) => {
            const n = i + 1, done = step > n, cur = step === n;
            return (
              <li key={t} className="flex shrink-0 items-center gap-2">
                <span className={`grid h-5 w-5 place-items-center rounded-full text-[10px] font-semibold ${done ? "bg-pine text-white" : cur ? "border-2 border-pine text-pine" : "border border-line text-muted"}`}>{done ? "✓" : n}</span>
                <span className={cur ? "font-semibold text-ink" : "text-muted"}>{t}</span>
                {i < STEPS.length - 1 && <span className="h-px w-4 bg-line" />}
              </li>
            );
          })}
        </ol>
      )}
    </header>
  );
}

/** Compact instructions card with a working Listen (browser text-to-speech) and Read more. */
export function Instructions({ lines }: { lines: string[] }) {
  const [open, setOpen] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  function listen() {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (speaking) { window.speechSynthesis.cancel(); setSpeaking(false); return; }
    const u = new SpeechSynthesisUtterance(lines.join(" "));
    u.onend = u.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(u);
  }
  return (
    <div className="rounded-2xl border border-clay/40 bg-clay-soft/60 p-4">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-sm font-semibold">Instructions</h2>
        <button onClick={listen} className="flex items-center gap-1.5 rounded-lg border border-clay/50 bg-white px-3 py-1 text-xs font-medium text-clay">
          {speaking ? <VolumeX size={13} /> : <Volume2 size={13} />} {speaking ? "Stop" : "Listen"}
        </button>
      </div>
      <ol className={`mt-2 space-y-1 text-xs leading-relaxed text-ink/70 ${open ? "" : "line-clamp-2"}`}>
        {lines.map((l, i) => <li key={i}>{i + 1}. {l}</li>)}
      </ol>
      <button onClick={() => setOpen(!open)} className="mt-1.5 flex items-center gap-1 text-xs font-medium text-pine">{open ? "Show less" : "Read more"}</button>
    </div>
  );
}

export type IvyState = "off" | "connecting" | "listening" | "speaking" | "idle";

/** The supplied Ivy animation (/ivy.gif). Still, greyed out when disconnected; animated when live. */
export function Ivy({ state, size = 88 }: { state: IvyState; size?: number }) {
  const ring =
    state === "listening" ? "ring-4 ring-cyan/50" :
    state === "speaking" ? "ring-4 ring-violet/40" :
    state === "connecting" ? "ring-4 ring-pine/30 ivy-connecting" : "ring-1 ring-line";
  // eslint-disable-next-line @next/next/no-img-element
  const img = state === "off"
    ? <img src="/ivy-static.png" alt="" width={size} height={size} className="opacity-50 grayscale" />
    : <img src="/ivy.gif" alt="" width={size} height={size} className={state === "idle" ? "opacity-90" : ""} />;
  return <span className={`inline-block shrink-0 overflow-hidden rounded-full bg-white ${ring}`} style={{ width: size, height: size }} role="img" aria-label={`Ivy: ${state}`}>{img}</span>;
}

export function MockBanner() {
  return (
    <div className="bg-clay-soft px-5 py-2 text-center text-xs text-clay">
      <b>MOCK MODE:</b> no OpenAI API key is set in backend/.env. Voice is off and all replies, strategy and outline text are scripted placeholders, not AI-generated.
    </div>
  );
}

export function Err({ msg }: { msg: string }) {
  return msg ? <p className="mt-3 rounded-xl bg-clay-soft px-4 py-2.5 text-sm text-clay">{msg}</p> : null;
}
