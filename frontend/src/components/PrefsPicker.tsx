"use client";
import { useEffect, useRef, useState } from "react";
import { Globe, Loader2, Mic, Pause, Play, RefreshCw } from "lucide-react";
import { api, PrefOptions, Prefs, previewUrl } from "@/lib/api";

let cached: Promise<PrefOptions> | null = null;
/** The languages and voices the server offers (fetched once per page). */
export function usePrefOptions() {
  const [opts, setOpts] = useState<PrefOptions | null>(null);
  useEffect(() => {
    cached = cached || api<PrefOptions>("/api/preferences/options");
    cached.then(setOpts).catch(() => { cached = null; });
  }, []);
  return opts;
}

// Samples already loaded on this page (replayed without another request), and samples that just failed (not
// requested again automatically; the student can press Retry).
const clips = new Map<string, string>();
const failed = new Map<string, { msg: string; until: number }>();
const FAIL_PAUSE_MS = 60_000;

const SUPPORT: Record<string, string> = { full: "Voice and text", beta: "Voice (beta) and text", text: "Text only" };

/** Language and voice choice, with a real preview of the selected voice. `compact` is the in-interview version. */
export function PrefsPicker({ value, onChange, compact = false, voiceEnabled = true, disabled = false }: {
  value: Prefs; onChange: (p: Partial<Prefs>) => void; compact?: boolean; voiceEnabled?: boolean; disabled?: boolean;
}) {
  const opts = usePrefOptions();
  const [playing, setPlaying] = useState<"" | "loading" | "playing">("");
  const [err, setErr] = useState("");
  const audio = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => { audio.current?.pause(); }, []);
  if (!opts) return null;
  const lang = opts.languages.find((l) => l.code === value.language) || opts.languages[0];
  const canVoice = voiceEnabled && lang.voice !== "text";

  const key = `${value.voice}-${value.language}`;
  const fail = (msg: string) => { failed.set(key, { msg, until: Date.now() + FAIL_PAUSE_MS }); setPlaying(""); setErr(msg); };

  /** Plays a real sample. Only shows "playing" once audio is actually playing; failures say so and offer Retry. */
  async function preview(retry = false) {
    if (playing === "playing") { audio.current?.pause(); setPlaying(""); return; }
    const recent = failed.get(key);
    if (!retry && recent && recent.until > Date.now()) { setErr(recent.msg); return; } // no repeat request; Retry is offered
    setErr(""); setPlaying("loading");
    let url = clips.get(key);
    if (!url) {
      try {
        const r = await fetch(previewUrl(value.voice, value.language));
        if (!r.ok) return fail(r.status === 503 ? "Voice samples are temporarily unavailable." : "This sample couldn't be loaded.");
        const blob = await r.blob();
        if (!blob.size) return fail("This sample couldn't be loaded.");
        url = URL.createObjectURL(blob);
        clips.set(key, url); failed.delete(key);
      } catch { return fail("Couldn't reach the server for this sample."); }
    }
    const a = new Audio(url);
    audio.current?.pause(); audio.current = a;
    a.onended = () => setPlaying("");
    a.onerror = () => { clips.delete(key); fail("This sample couldn't be played."); };
    try { await a.play(); setPlaying("playing"); } catch { setPlaying(""); setErr("Your browser didn't play the sample. Press play again."); }
  }
  const errNote = err && (
    <span className="text-warn"> {err}{" "}
      {failed.has(key) && (
        <button type="button" onClick={() => preview(true)} className="inline-flex items-center gap-1 font-semibold text-brand underline-offset-2 hover:underline">
          <RefreshCw size={11} /> Retry
        </button>
      )}
    </span>
  );

  const sel = "w-full appearance-none rounded-lg border border-line bg-white py-2 pl-9 pr-8 text-sm text-ink outline-none transition hover:border-gold/60 focus:border-brand focus:ring-4 focus:ring-brand/10 disabled:opacity-60 bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2212%22 height=%2212%22 viewBox=%220 0 24 24%22 fill=%22none%22 stroke=%22%236F6A5D%22 stroke-width=%222%22><path d=%22m6 9 6 6 6-6%22/></svg>')] bg-[length:12px] bg-[right_0.75rem_center] bg-no-repeat";
  return (
    <div className={compact ? "flex flex-wrap items-center gap-2" : "space-y-2"}>
      <div className={compact ? "grid w-full grid-cols-2 gap-2 sm:w-auto sm:grid-cols-[170px_190px]" : "grid gap-3 sm:grid-cols-2"}>
        <label className="relative block">
          <span className={compact ? "sr-only" : "label"}>Conversation language</span>
          <Globe size={15} className={`pointer-events-none absolute left-3 text-brand ${compact ? "top-1/2 -translate-y-1/2" : "bottom-2.5"}`} />
          <select className={sel} value={value.language} disabled={disabled} aria-label="Conversation language" onChange={(e) => { setErr(""); onChange({ language: e.target.value }); }}>
            {opts.languages.map((l) => (
              <option key={l.code} value={l.code}>{l.native === l.name ? l.name : `${l.name} · ${l.native}`}{l.voice === "full" ? "" : ` (${l.voice === "beta" ? "voice beta" : "text only"})`}</option>
            ))}
          </select>
        </label>
        <div className="flex items-end gap-2">
          <label className="relative block flex-1">
            <span className={compact ? "sr-only" : "label"}>Ivy&rsquo;s voice</span>
            <Mic size={15} className={`pointer-events-none absolute left-3 text-brand ${compact ? "top-1/2 -translate-y-1/2" : "bottom-2.5"}`} />
            <select className={sel} value={value.voice} disabled={disabled || !canVoice} aria-label="Ivy's voice" onChange={(e) => { audio.current?.pause(); setPlaying(""); setErr(""); onChange({ voice: e.target.value }); }}>
              {opts.voices.map((v) => <option key={v.id} value={v.id}>{v.label}{v.note ? ` · ${v.note}` : ""}</option>)}
            </select>
          </label>
          <button type="button" onClick={() => preview()} disabled={!canVoice || playing === "loading"} title="Play a short sample of this voice in this language"
            aria-label={playing === "playing" ? "Stop voice preview" : "Play voice preview"}
            className="grid h-[38px] w-[38px] shrink-0 place-items-center rounded-lg border border-gold/50 bg-gold-soft text-deep transition hover:bg-gold/25 disabled:opacity-50">
            {playing === "loading" ? <Loader2 size={15} className="animate-spin" /> : playing === "playing" ? <Pause size={15} /> : <Play size={15} fill="currentColor" />}
          </button>
        </div>
      </div>
      {!compact && (
        <p className="text-xs text-muted">
          <b className="text-ink">{SUPPORT[lang.voice]}.</b> {lang.note || "Ivy speaks and understands this language."}{" "}
          {canVoice && "Press play to hear a real sample of the voice."}
          {errNote}
        </p>
      )}
      {compact && (lang.note || err) && <p className="w-full text-[11px] text-muted">{err ? errNote : lang.note}</p>}
    </div>
  );
}
