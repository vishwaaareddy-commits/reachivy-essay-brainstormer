"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Msg, WS_BASE } from "./api";

const dbg = (...a: unknown[]) => console.info("[voice]", ...a); // browser-side stage log (never logs transcript text)

export type VoiceStatus = "idle" | "connecting" | "live" | "ended" | "error";
/** The server said voice cannot start for now (refused, busy or not set up): not worth retrying until `until`. */
export type VoiceBlock = { code: string; message: string; until: number };
const BLOCKING = new Set(["voice_denied", "voice_busy", "voice_off"]);

// Downsamples the microphone to 24 kHz mono PCM16 in 40 ms frames (runs on the audio thread).
const WORKLET = `
class Down extends AudioWorkletProcessor {
  constructor() { super(); this.buf = []; this.pos = 0; this.ratio = sampleRate / 24000; this.out = new Int16Array(960); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) this.buf.push(ch[i]);
    while (this.pos + 1 < this.buf.length) {
      const i = Math.floor(this.pos), f = this.pos - i;
      const v = this.buf[i] * (1 - f) + this.buf[i + 1] * f;
      this.out[this.n++] = Math.max(-1, Math.min(1, v)) * 32767;
      this.pos += this.ratio;
      if (this.n === 960) { this.port.postMessage(this.out.buffer.slice(0)); this.n = 0; }
    }
    const drop = Math.floor(this.pos);
    if (drop > 0) { this.buf = this.buf.slice(drop); this.pos -= drop; }
    return true;
  }
}
registerProcessor("pcm-down", Down);
`;

/**
 * Live voice through our own backend relay (/api/voice/ws) to OpenRouter's Realtime API.
 * The browser never sees an API key. The server saves every transcript line (spoken or typed) to the session
 * and echoes it back here; this hook only displays it. Typed-only mode does not use this hook's socket at all.
 */
export function useRealtime(sessionId: string, onMessage: (m: Msg) => void, onComplete?: (reason: string) => void) {
  const completeRef = useRef(onComplete);
  completeRef.current = onComplete;
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [blocked, setBlocked] = useState<VoiceBlock | null>(null);
  const [muted, setMuted] = useState(false);
  const [level, setLevel] = useState(0);
  const [activity, setActivity] = useState<"idle" | "listening" | "thinking" | "speaking">("idle");
  const ws = useRef<WebSocket | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const mic = useRef<MediaStream | null>(null);
  const node = useRef<AudioWorkletNode | null>(null);
  const sources = useRef<Set<AudioBufferSourceNode>>(new Set());
  const nextT = useRef(0);
  const live = useRef(false);
  const mutedRef = useRef(false);
  const closing = useRef<Promise<void>>(Promise.resolve());
  const resolveClosed = useRef<(() => void) | null>(null);
  const stats = useRef({ frames: 0, peak: 0, rxBytes: 0, win: 0 });
  const timers = useRef<ReturnType<typeof setInterval>[]>([]);
  const ending = useRef(false); // the student (or the app) ended the call, so a close is expected

  const stopPlayback = useCallback(() => {
    sources.current.forEach((s) => { try { s.onended = null; s.stop(); } catch {} });
    sources.current.clear();
    nextT.current = 0;
    // Nothing is playing any more: never leave the panel saying "Ivy is speaking" (the student would think Ivy isn't listening).
    setActivity((a) => (a === "speaking" ? "idle" : a));
  }, []);

  const teardownAudio = useCallback(() => {
    live.current = false;
    timers.current.forEach(clearInterval); timers.current = [];
    setLevel(0);
    node.current?.disconnect(); node.current = null;
    mic.current?.getTracks().forEach((t) => t.stop()); mic.current = null;
    stopPlayback();
    ctx.current?.close().catch(() => {}); ctx.current = null;
    setActivity("idle");
  }, [stopPlayback]);

  const playPcm = useCallback((buf: ArrayBuffer) => {
    const c = ctx.current;
    if (!c) return;
    stats.current.rxBytes += buf.byteLength;
    const i16 = new Int16Array(buf.slice(0, buf.byteLength - (buf.byteLength % 2)));
    if (!i16.length) return;
    const f = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) f[i] = i16[i] / 32768;
    const ab = c.createBuffer(1, f.length, 24000);
    ab.copyToChannel(f, 0);
    const src = c.createBufferSource();
    src.buffer = ab; src.connect(c.destination);
    const t = Math.max(c.currentTime + 0.03, nextT.current);
    src.start(t); nextT.current = t + ab.duration;
    sources.current.add(src);
    setActivity("speaking");
    src.onended = () => { sources.current.delete(src); if (sources.current.size === 0) setActivity((a) => (a === "speaking" ? "idle" : a)); };
  }, []);

  const stop = useCallback((why?: string) => {
    const sock = ws.current;
    ending.current = true;
    teardownAudio();
    setMuted(false); mutedRef.current = false;
    if (why) setNotice(why);
    setStatus((s) => (s === "error" || s === "idle" ? s : "ended"));
    if (sock && sock.readyState <= 1) {
      // Ask the server to finish: it waits for in-flight student transcripts, then replies "closed".
      closing.current = new Promise<void>((res) => { resolveClosed.current = res; setTimeout(res, 14000); });
      try { sock.send(JSON.stringify({ type: "end" })); } catch { sock.close(); }
    }
  }, [teardownAudio]);

  useEffect(() => () => { ws.current?.close(); teardownAudio(); }, [teardownAudio]);

  const start = useCallback(async () => {
    setError(""); setNotice(""); setStatus("connecting"); setMuted(false); mutedRef.current = false;
    ending.current = false;
    try {
      // Browsers only expose the microphone on https or localhost (e.g. not on http://192.168.x.x from a phone).
      if (!window.isSecureContext)
        throw new Error("Voice needs a secure page: open the app on localhost or over https. You can continue by typing.");
      if (!navigator.mediaDevices?.getUserMedia || typeof AudioWorkletNode === "undefined")
        throw new Error("This browser does not support live voice. Use Chrome or Edge, or continue by typing.");
      try {
        mic.current = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        });
      } catch (e: any) {
        const n = e?.name;
        throw new Error(
          n === "NotAllowedError" || n === "SecurityError"
            ? "Microphone access was blocked. Allow it in the browser's address bar and press Reconnect, or continue by typing."
            : n === "NotFoundError"
            ? "No microphone was found. Plug one in and press Reconnect, or continue by typing."
            : n === "NotReadableError"
            ? "The microphone is being used by another app (for example a video call). Close it and press Reconnect, or continue by typing."
            : "Could not open the microphone. You can continue by typing."
        );
      }
      const trk = mic.current!.getAudioTracks()[0];
      dbg("mic opened:", trk.label || "(unlabelled)", JSON.stringify(trk.getSettings()), "muted:", trk.muted);
      trk.onmute = () => dbg("WARNING: the microphone track was muted by the browser/OS");
      trk.onunmute = () => dbg("microphone track unmuted");
      trk.onended = () => dbg("WARNING: the microphone track ended (device unplugged or permission revoked)");
      const c = new AudioContext();
      ctx.current = c;
      c.onstatechange = () => {
        dbg("audio context state:", c.state);
        if (c.state === "suspended" && live.current) c.resume().then(() => dbg("audio context resumed")).catch(() => {});
      };
      await c.resume();
      dbg("audio context running:", c.state, "sampleRate", c.sampleRate);
      const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
      await c.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      const n = new AudioWorkletNode(c, "pcm-down");
      node.current = n;
      // Route the capture node to the destination through a silent gain so the browser always pulls it.
      const mute0 = c.createGain(); mute0.gain.value = 0;
      c.createMediaStreamSource(mic.current!).connect(n);
      n.connect(mute0); mute0.connect(c.destination);

      const sock = new WebSocket(`${WS_BASE}/api/voice/ws?session_id=${encodeURIComponent(sessionId)}`);
      sock.binaryType = "arraybuffer";
      ws.current = sock;
      let gotReady = false, lastCode = "";
      n.port.onmessage = (ev) => {
        const buf = ev.data as ArrayBuffer;
        const i16 = new Int16Array(buf);
        let pk = 0;
        for (let i = 0; i < i16.length; i++) { const a = Math.abs(i16[i]); if (a > pk) pk = a; }
        const st = stats.current; st.frames++; st.win++; if (pk > st.peak) st.peak = pk;
        // While muted, keep the stream alive with silence (the server and model see a continuous, quiet mic).
        if (live.current && sock.readyState === 1) sock.send(mutedRef.current ? new ArrayBuffer(buf.byteLength) : buf);
      };
      sock.onmessage = (ev) => {
        if (ev.data instanceof ArrayBuffer) { playPcm(ev.data); return; }
        let e: any;
        try { e = JSON.parse(ev.data); } catch { return; }
        if (e.type === "error") lastCode = e.code || "";
        switch (e.type) {
          case "ready":
            gotReady = true; live.current = true; setStatus("live");
            dbg("server ready: streaming microphone audio");
            {
              let shown = 0;
              timers.current.push(setInterval(() => {            // live mic level meter (~7 Hz, decays)
                const pk = mutedRef.current ? 0 : stats.current.peak; shown = Math.max(Math.sqrt(pk / 32768), shown * 0.6);
                setLevel(shown);
              }, 140));
              timers.current.push(setInterval(() => {            // stage log every 5 s
                const st = stats.current;
                dbg(`mic frames sent in last 5s: ${st.win} (expect ~125), peak ${st.peak}/32768, ctx=${c.state}, ws=${sock.readyState}, buffered=${sock.bufferedAmount}B, coach audio received total=${(st.rxBytes / 48000).toFixed(1)}s, tab=${document.visibilityState}`);
                st.win = 0; st.peak = 0;
              }, 5000));
            }
            break;
          case "activity": // "idle" = the student stopped talking; Ivy is now working out what to say
            if (e.value === "listening") setActivity("listening");
            else if (e.value === "idle") setActivity((a) => (a === "listening" ? "thinking" : a));
            break;
          case "response_done":
            // A reply that ended with nothing left to play (cancelled, failed, or already finished) hands the turn back.
            setActivity((a) => (a === "thinking" || (a === "speaking" && sources.current.size === 0) ? "idle" : a));
            break;
          case "clear": dbg("speech detected: dropping queued coach audio"); stopPlayback(); break;
          case "notice": setNotice(e.message || ""); break;
          case "mic_silent":
            dbg("server reports NO microphone audio arriving");
            setNotice("The server is not receiving any microphone audio. Check the browser's microphone permission and the selected input device, or continue by typing.");
            break;
          case "student_pending":
            dbg("student turn detected, transcribing");
            setActivity((a) => (a === "speaking" ? a : "thinking"));
            onMessage({ id: e.id, role: "student", content: "…" });
            break;
          case "student_final": onMessage({ id: e.id, role: "student", content: e.text }); break;
          case "student_drop": onMessage({ id: e.id, role: "student", content: "" }); break;
          case "coach": dbg("coach line received"); onMessage({ id: e.id, role: "assistant", content: e.text }); break;
          case "complete": dbg("server says the interview is complete:", e.reason); completeRef.current?.(e.reason || "enough_information"); break;
          case "limit": stop("The voice time limit was reached. Press Reconnect to continue, or type."); break;
          case "error":
            dbg("server error:", e.code || "", e.message);
            if (BLOCKING.has(e.code)) setBlocked({ code: e.code, message: e.message, until: Date.now() + (e.retry_after || 60) * 1000 });
            else setError(e.message || "Voice error");
            break;
          case "prefs_applied": dbg("language updated mid-call:", e.language); break;
          case "closed": resolveClosed.current?.(); break;
        }
      };
      sock.onerror = () => { if (!gotReady) setError((m) => m || "Could not connect to the voice service. Is the backend running?"); };
      sock.onopen = () => dbg("websocket open");
      sock.onclose = (ev) => {
        dbg("websocket closed", ev.code, ev.reason || "");
        resolveClosed.current?.();
        teardownAudio();
        setStatus((s) => (s === "connecting" ? "error" : s === "live" ? "ended" : s));
        if (!gotReady) setError((m) => m || (BLOCKING.has(lastCode) ? "" : "The voice connection could not be started."));
        else if (!ending.current) // dropped by the network or the server, not by the student
          setNotice((m) => m || "The voice connection was lost. Everything said so far is saved: press Reconnect, or keep typing.");
        ws.current = null;
      };
    } catch (e: any) {
      teardownAudio();
      ws.current?.close(); ws.current = null;
      setError(e?.message || "Could not start voice");
      setStatus("error");
    }
  }, [sessionId, onMessage, playPcm, stopPlayback, stop, teardownAudio]);

  const toggleMute = useCallback(() => {
    const t = mic.current?.getAudioTracks()[0];
    if (!t) return;
    t.enabled = !t.enabled;
    mutedRef.current = !t.enabled;
    setMuted(!t.enabled);
  }, []);

  /** Send typed text into the live voice session; the server saves it and echoes it back for display. */
  const sendText = useCallback((text: string) => {
    if (ws.current?.readyState !== 1 || !live.current) return false;
    ws.current.send(JSON.stringify({ type: "text", text }));
    setActivity("thinking");
    return true;
  }, []);

  /** A tapped suggestion chip: steers Ivy's next spoken question without being recorded as the student's words. */
  const sendFocus = useCallback((text: string) => {
    if (ws.current?.readyState !== 1 || !live.current) return false;
    ws.current.send(JSON.stringify({ type: "focus", text }));
    setActivity("thinking");
    return true;
  }, []);

  /** The student changed language mid-call: the server reloads the preferences and updates Ivy without hanging up. */
  const sendPrefs = useCallback(() => {
    if (ws.current?.readyState !== 1 || !live.current) return false;
    ws.current.send(JSON.stringify({ type: "prefs" }));
    return true;
  }, []);

  /** "I'm done speaking": ends the student's turn manually if automatic turn detection did not. */
  const commitTurn = useCallback(() => {
    if (ws.current?.readyState !== 1 || !live.current) return false;
    dbg("manual end-of-turn requested");
    ws.current.send(JSON.stringify({ type: "commit" }));
    return true;
  }, []);

  /** Resolves once the server has saved the last transcript lines (call after stop(), before extraction). */
  const flush = useCallback(async () => { await closing.current; }, []);

  return { status, error, notice, muted, activity, level, blocked, setBlocked, start, stop, toggleMute, sendText, sendFocus, sendPrefs, commitTurn, flush };
}
