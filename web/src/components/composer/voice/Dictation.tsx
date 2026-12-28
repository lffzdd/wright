import { Microphone, X } from "@phosphor-icons/react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { formatShortcut } from "../../../app/shortcuts";
import { useT } from "../../../i18n";
import type { DictationControl } from "./useDictation";

const BARS = 24;
const KEY = "Control+KeyM";
const isKey = (event: KeyboardEvent) => event.code === "KeyM" && event.ctrlKey && !event.metaKey && !event.altKey;

/** Handles the keys of dictation in the composer; true when the event was one of them. */
export function dictationKey(event: KeyboardEvent, voice: DictationControl): boolean {
  const { phase } = voice.state;
  if (event.type === "keyup") {
    // Either key of the pair may be let go first.
    if (event.code === "KeyM" || event.key === "Control") voice.up();
    return false;
  }
  if (event.key === "Escape" && (phase === "recording" || phase === "starting" || phase === "failed")) voice.cancel();
  else if (isKey(event)) { if (!event.repeat) voice.down(); } else return false;
  event.preventDefault();
  event.stopPropagation();
  return true;
}

export function DictationButton({ voice }: { voice: DictationControl }) {
  const tr = useT();
  const { phase } = voice.state;
  const on = phase === "recording" || phase === "starting";
  const label = tr(on ? "web.voice.stop" : "web.voice.start");
  return <button type="button" className={`icon-button composer-voice${on ? " on" : ""}`} aria-pressed={on}
    aria-label={label} data-tip={on ? undefined : `${label} (${formatShortcut(KEY)})`} disabled={phase === "writing"}
    onPointerDown={(event) => {
      if (event.button !== 0) return;
      // The cursor stays in the text, where the words will go.
      event.preventDefault();
      event.currentTarget.setPointerCapture?.(event.pointerId);
      voice.down();
    }}
    onPointerUp={voice.up} onPointerCancel={voice.up} onContextMenu={(event) => event.preventDefault()}
    onKeyDown={(event) => {
      if ((event.key !== " " && event.key !== "Enter") || event.repeat) return;
      event.preventDefault();
      voice.down();
    }}
    onKeyUp={(event) => { if (event.key === " " || event.key === "Enter") voice.up(); }}>
    <Microphone size={15} weight={on ? "fill" : "regular"} />
  </button>;
}

/** What becomes of the recording, above the buttons of the composer. */
export function DictationStrip({ voice, onSettings }: { voice: DictationControl; onSettings?: () => void }) {
  const tr = useT();
  const { phase, provider, startedAt, handsFree, problem, help } = voice.state;
  if (phase === "idle") return null;
  const close = <button type="button" className="icon-button" aria-label={tr("web.voice.cancel")}
    data-tip={`${tr("web.voice.cancel")} (Esc)`} onClick={voice.cancel}><X size={14} /></button>;
  // Usually over before it shows; it stays while the browser asks for permission.
  if (phase === "starting") {
    return <div className="voice-strip starting"><span role="status">{tr("web.voice.waiting")}</span>{close}</div>;
  }
  if (phase === "failed") {
    return <div className="voice-strip failed">
      <span role="alert">{problem}</span>
      {help === "again" && <button type="button" className="text-button" onClick={voice.again}>{tr("web.retry")}</button>}
      {help === "settings" && onSettings
        && <button type="button" className="text-button" onClick={onSettings}>{tr("web.open_model_settings")}</button>}
      {close}
    </div>;
  }
  if (phase === "writing") {
    return <div className="voice-strip"><span role="status">{tr("web.voice.writing", { provider })}</span>{close}</div>;
  }
  return <div className="voice-strip recording">
    <Levels level={voice.level} />
    <Elapsed since={startedAt} />
    <span role="status">{tr(handsFree ? "web.voice.press_again" : "web.voice.let_go", { provider })}</span>
    {close}
  </div>;
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(since);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - since) / 1000));
  return <span className="voice-time">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</span>;
}

/** The last seconds as bars, so that a silent microphone is noticed while talking. */
function Levels({ level }: { level: () => number }) {
  const bars = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const heights = Array<number>(BARS).fill(0);
    const timer = window.setInterval(() => {
      heights.push(level());
      heights.shift();
      heights.forEach((height, n) => {
        (bars.current?.children[n] as HTMLElement | undefined)?.style.setProperty("--level", height.toFixed(2));
      });
    }, 80);
    return () => window.clearInterval(timer);
  }, [level]);
  return <span ref={bars} className="voice-levels" aria-hidden="true">
    {Array.from({ length: BARS }, (_, n) => <i key={n} />)}
  </span>;
}
