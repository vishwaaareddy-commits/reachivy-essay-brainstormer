"use client";
import { Check } from "lucide-react";
import type { SessionData } from "@/lib/api";

export const STEPS = ["Your details", "Interview with Ivy", "Analysis", "Strategy report"];

/** The ReachIvy logo mark: the golden figure from the ReachIvy logo (public/brand/ivy-figure.png). */
export function LogoMark({ size = 30 }: { size?: number }) {
  return <img src="/brand/ivy-figure.png" alt="" aria-hidden width={Math.round(size * 0.5)} height={size} className="shrink-0 object-contain" style={{ height: size, width: "auto" }} />;
}

/** The golden REACHIVY wordmark from the logo. */
export function Wordmark({ height = 26 }: { height?: number; light?: boolean }) {
  return <img src="/brand/reachivy-wordmark.png" alt="ReachIvy" style={{ height, width: "auto" }} className="shrink-0 select-none" />;
}

/** The full lockup: figure + wordmark. */
export function Logo({ size = 44 }: { size?: number }) {
  return (
    <span className="flex items-center gap-2">
      <LogoMark size={size} />
      <Wordmark height={Math.round(size * 0.5)} />
    </span>
  );
}

export function Header({ step, onHome, session }: { step: number; onHome: () => void; session?: SessionData | null }) {
  return (
    <header className="sticky top-0 z-30 border-b border-brand/80 bg-paper/95 backdrop-blur print:hidden">
      <div className="shell flex h-[68px] items-center justify-between gap-4">
        <button onClick={onHome} className="flex min-w-0 items-center gap-4" aria-label="ReachIvy home">
          <Logo size={48} />
          <span aria-hidden className={`hidden h-9 w-px bg-gold/50 ${step >= 2 ? "2xl:block" : "sm:block"}`} />
          <span className={`hidden whitespace-nowrap font-serif text-xl italic text-ink ${step >= 2 ? "2xl:block" : "sm:block"}`}>AI Essay Brainstormer</span>
        </button>

        {step >= 2 && (
          <ol className="hidden items-center gap-1 md:flex" aria-label="Progress">
            {STEPS.map((t, i) => {
              const n = i + 1, done = step > n, cur = step === n;
              return (
                <li key={t} aria-current={cur ? "step" : undefined} className="flex items-center gap-1">
                  <span className={`flex items-center gap-2 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${cur ? "bg-brand text-white" : done ? "text-brand" : "text-muted"}`}>
                    <span className={`grid h-5 w-5 place-items-center rounded-full text-[10px] font-bold ${cur ? "bg-white/15" : done ? "bg-brand text-white" : "border border-line bg-cream"}`}>
                      {done ? <Check size={11} strokeWidth={3} /> : n}
                    </span>
                    <span className={cur ? "" : "hidden xl:inline"}>{t}</span>
                  </span>
                  {i < STEPS.length - 1 && <span className={`h-px w-4 ${done ? "bg-brand" : "bg-line"}`} />}
                </li>
              );
            })}
          </ol>
        )}

        <div className="flex shrink-0 items-center gap-3">
          {session && step >= 2 && <span className="hidden max-w-[220px] truncate text-xs text-muted 2xl:inline"><b className="text-ink">{session.college}</b> · {session.word_limit} words</span>}
          <span className="flex items-center gap-2 whitespace-nowrap rounded-full border border-brand/25 bg-brand-soft/70 px-3 py-1.5 text-xs font-medium text-brand">
            <span className="h-2 w-2 rounded-full bg-ok" /> Powered by AI
          </span>
        </div>
      </div>
      {step >= 2 && (
        <div className="shell flex items-center gap-2 pb-2 md:hidden" aria-hidden>
          {STEPS.map((t, i) => <span key={t} className={`h-1 flex-1 rounded-full ${step > i ? "bg-brand" : "bg-line"}`} />)}
          <span className="ml-1 text-[11px] font-semibold text-brand">{STEPS[step - 1]}</span>
        </div>
      )}
    </header>
  );
}

/** Ivy's identity: the ReachIvy figure in a cream medallion with a gold ring, optionally with a live status dot. */
export function IvyAvatar({ size = 36, online = false }: { size?: number; online?: boolean }) {
  return (
    <span aria-hidden className="relative grid shrink-0 place-items-center rounded-full border border-gold/60 bg-gradient-to-b from-cream to-gold-soft" style={{ width: size, height: size }}>
      <img src="/brand/ivy-figure.png" alt="" style={{ height: size * 0.74, width: "auto" }} />
      {online && <span className="absolute bottom-0 right-0 h-[26%] w-[26%] rounded-full bg-ok ring-2 ring-cream" />}
    </span>
  );
}

export function MockBanner() {
  return (
    <div className="bg-warn-soft px-5 py-2 text-center text-xs text-warn print:hidden">
      <b>MOCK MODE:</b> no AI key (OPENROUTER_API_KEY) is set in backend/.env. Voice is off and all replies, analysis and report text are scripted placeholders, not AI-generated.
    </div>
  );
}

export function Err({ msg }: { msg: string }) {
  return msg ? <p role="alert" className="mt-3 rounded-lg border border-warn/30 bg-warn-soft px-4 py-2.5 text-sm text-warn">{msg}</p> : null;
}
