import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../../api";
import { useT } from "../../../i18n";
import { record, type Recorder } from "./recorder";
import { speech } from "./speech";
import { toWav } from "./wav";

/** A press shorter than this only starts; the next one ends the recording. */
export const TAP_MS = 350;
const SHORTEST_MS = 400;
const LONGEST_MS = 300_000;

export type Dictation = {
  phase: "idle" | "starting" | "recording" | "writing" | "failed";
  /** Who the recording goes to. */
  provider: string;
  startedAt: number;
  /** Goes on without a finger on it. */
  handsFree: boolean;
  problem: string;
  /** What helps against the problem. */
  help: "settings" | "again" | "";
};

const IDLE: Dictation = {
  phase: "idle", provider: "", startedAt: 0, handsFree: false, problem: "", help: "",
};

const REFUSED: Record<string, string> = {
  NotAllowedError: "web.voice.no_permission",
  SecurityError: "web.voice.no_permission",
  NotFoundError: "web.voice.no_microphone",
  NotReadableError: "web.voice.microphone_busy",
};

/** Hold to talk: what is said goes to `insert` as text once the button or key is let go. */
export function useDictation({ sessionId, projectId, insert }: {
  sessionId: string; projectId: string | null; insert: (text: string) => void;
}) {
  const tr = useT();
  const [state, setState] = useState<Dictation>(IDLE);
  const recorder = useRef<Recorder | null>(null);
  const providerRef = useRef("");
  const waiting = useRef<Blob | null>(null);
  // The press under way: it may end before the microphone has opened.
  const press = useRef<{ at: number; released: boolean } | null>(null);
  const phase = useRef<Dictation["phase"]>("idle");
  const latest = useRef(insert);
  useEffect(() => { latest.current = insert; }, [insert]);

  const show = useCallback((next: Dictation) => { phase.current = next.phase; setState(next); }, []);
  const fail = useCallback((problem: string, help: Dictation["help"] = "") =>
    show({ ...IDLE, phase: "failed", problem, help }), [show]);

  const send = useCallback(async (audio: Blob, provider: string) => {
    show({ ...IDLE, phase: "writing", provider });
    waiting.current = audio;
    try {
      const { text } = await speech.writeDown(audio, sessionId, projectId);
      waiting.current = null;
      if (phase.current !== "writing") return;
      if (!text) { fail(tr("web.voice.nothing")); return; }
      show(IDLE);
      latest.current(text);
    } catch (reason) {
      if (phase.current !== "writing") return;
      fail(reason instanceof ApiError ? reason.message : tr("web.voice.offline"), "again");
    }
  }, [show, fail, tr, sessionId, projectId]);

  const finish = useCallback(async () => {
    const current = recorder.current;
    if (!current) return;
    recorder.current = null;
    const { at } = press.current ?? { at: 0 };
    press.current = null;
    const length = performance.now() - at;
    const provider = providerRef.current;
    show({ ...IDLE, phase: "writing", provider });
    const recorded = await current.stop();
    if (length < SHORTEST_MS) { show(IDLE); return; }
    try {
      await send(await toWav(recorded), provider);
    } catch { fail(tr("web.voice.unreadable")); }
  }, [show, send, fail, tr]);

  const cancel = useCallback(() => {
    press.current = null;
    waiting.current = null;
    recorder.current?.cancel();
    recorder.current = null;
    show(IDLE);
  }, [show]);

  const start = useCallback(async () => {
    const mine = { at: performance.now(), released: false };
    press.current = mine;
    show({ ...IDLE, phase: "starting" });
    try {
      const { provider } = await speech.model(projectId);
      providerRef.current = provider;
    } catch (reason) {
      if (press.current !== mine) return;
      if (reason instanceof ApiError) fail(reason.message, "settings");
      else fail(tr("web.voice.offline"));
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) { fail(tr("web.voice.insecure")); return; }
    try {
      const opened = await record();
      if (press.current !== mine) { opened.cancel(); return; }
      recorder.current = opened;
      // The browser may have asked first, and the finger is long gone: it goes on until the next press.
      mine.at = performance.now();
      show({ ...IDLE, phase: "recording", provider: providerRef.current, startedAt: Date.now(), handsFree: mine.released });
    } catch (reason) {
      if (press.current !== mine) return;
      const name = reason instanceof DOMException ? reason.name : "";
      fail(tr(REFUSED[name] ?? "web.voice.no_microphone"));
    }
  }, [show, fail, tr, projectId]);

  const down = useCallback(() => {
    if (phase.current === "recording") { finish().catch(() => undefined); return; }
    if (phase.current === "idle" || phase.current === "failed") start().catch(() => undefined);
  }, [start, finish]);

  const up = useCallback(() => {
    const current = press.current;
    if (!current || current.released) return;
    current.released = true;
    if (phase.current !== "recording") return;
    if (performance.now() - current.at >= TAP_MS) finish().catch(() => undefined);
    else setState((shown) => ({ ...shown, handsFree: true }));
  }, [finish]);

  const again = useCallback(() => {
    if (waiting.current) send(waiting.current, providerRef.current).catch(() => undefined);
  }, [send]);

  const recording = state.phase === "recording";
  useEffect(() => {
    if (!recording) return;
    const timer = window.setTimeout(() => { finish().catch(() => undefined); }, LONGEST_MS);
    // A key let go in another window is never heard of here.
    window.addEventListener("blur", up);
    return () => { window.clearTimeout(timer); window.removeEventListener("blur", up); };
  }, [recording, finish, up]);
  useEffect(() => () => { recorder.current?.cancel(); recorder.current = null; press.current = null; }, []);

  const level = useCallback(() => recorder.current?.level() ?? 0, []);
  return { state, down, up, cancel, again, level };
}

export type DictationControl = ReturnType<typeof useDictation>;
