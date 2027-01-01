import { useEffect, useEffectEvent, useRef, useState } from "react";
import "@xterm/xterm/css/xterm.css";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { UserTerminal } from "../../types";

type Frame = { type: "output"; data: string } | { type: "busy"; busy: boolean } | { type: "exit"; code: number | null };
/** Text to type into the shell; a new `request` sends it again. */
export type ShellInput = { text: string; request: number };

const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function shellTheme() {
  return {
    background: cssVar("--term-bg"),
    foreground: cssVar("--term-fg"),
    cursor: cssVar("--term-accent"),
    cursorAccent: cssVar("--term-bg"),
    selectionBackground: `${cssVar("--term-accent")}55`,
  };
}

/** The font of code. Prompt themes draw icons from Nerd Fonts; one the system has fills them in. */
const shellFont = () => ({
  fontFamily: `${cssVar("--font-mono")}, "Symbols Nerd Font Mono", "MesloLGS NF", "MesloLGS Nerd Font"`,
  fontSize: Number.parseFloat(cssVar("--code-size")) || 13,
});

/** One interactive shell: xterm.js on the terminal's WebSocket. Output from before the page opened is replayed. */
export function ShellView({ shell, active, takesFocus = true, input, onEnded, onBusy }: {
  shell: UserTerminal;
  active: boolean;
  /** Whether showing it moves the cursor into it. */
  takesFocus?: boolean;
  input?: ShellInput | null;
  onEnded: (code: number | null) => void;
  /** A command started (true) or finished (false). */
  onBusy?: (busy: boolean) => void;
}) {
  const tr = useT();
  const host = useRef<HTMLDivElement>(null);
  const socket = useRef<WebSocket | null>(null);
  const fitNow = useRef<() => void>(() => undefined);
  const focusNow = useRef<() => void>(() => undefined);
  const [problem, setProblem] = useState("");
  const ended = useEffectEvent((code: number | null) => onEnded(code));
  const busyChanged = useEffectEvent((busy: boolean) => onBusy?.(busy));
  const exitNote = useEffectEvent((code: number | null) => tr("web.terminal.exited", { code: code ?? "?" }));
  const lostNote = useEffectEvent(() => setProblem(tr("web.terminal.disconnected")));
  // What is typed, or sent here to be run, waits until the socket is open.
  const queued = useRef<string[]>([]);
  const flush = useEffectEvent(() => {
    const ws = socket.current;
    if (ws?.readyState !== WebSocket.OPEN) return;
    for (const data of queued.current.splice(0)) ws.send(JSON.stringify({ type: "input", data }));
  });
  const shown = useEffectEvent(() => {
    if (!active) return;
    fitNow.current();
    if (takesFocus) focusNow.current();
  });
  const terminalId = shell.terminal_id;
  useEffect(() => {
    let disposed = false;
    let cleanup = () => undefined as void;
    Promise.all([
      import("@xterm/xterm"), import("@xterm/addon-fit"), import("@xterm/addon-webgl"),
    ]).then(([{ Terminal }, { FitAddon }, { WebglAddon }]) => {
      const node = host.current;
      if (disposed || !node) return;
      const term = new Terminal({
        cursorBlink: true, lineHeight: 1.25, scrollback: 5000,
        ...shellFont(),
        // Programs pick colours for a dark window; yellow on the light theme could not be read.
        theme: shellTheme(), minimumContrastRatio: 4.5, allowProposedApi: false,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(node);
      // The canvas renderer draws colours and cell sizes itself; the DOM renderer would inject
      // <style> tags, which the console's Content-Security-Policy refuses.
      try {
        const webgl = new WebglAddon();
        webgl.onContextLoss(() => webgl.dispose());
        term.loadAddon(webgl);
      } catch { /* No WebGL: text still renders, without the theme colours. */ }
      const ws = new WebSocket(api.terminalStreamUrl(terminalId));
      socket.current = ws;
      const send = (frame: Record<string, unknown>) => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(frame));
      };
      const resize = () => {
        if (!node.offsetParent) return;
        fit.fit();
        send({ type: "resize", cols: term.cols, rows: term.rows });
      };
      fitNow.current = resize;
      focusNow.current = () => term.focus();
      // xterm.js loads after the pane is on screen; only now can it take the cursor.
      shown();
      ws.onopen = () => { resize(); flush(); };
      ws.onmessage = (event) => {
        const frame = JSON.parse(String(event.data)) as Frame;
        if (frame.type === "output") term.write(frame.data);
        else if (frame.type === "busy") busyChanged(frame.busy);
        else {
          term.write(`\r\n\x1b[2m${exitNote(frame.code)}\x1b[0m\r\n`);
          ended(frame.code);
        }
      };
      ws.onerror = () => lostNote();
      const typing = term.onData((data) => { queued.current.push(data); flush(); });
      const observer = new ResizeObserver(() => resize());
      observer.observe(node);
      // The theme follows the page's light/dark class and accent, and the letters its code font and size.
      const followFont = () => {
        const { fontFamily, fontSize } = shellFont();
        if (term.options.fontFamily === fontFamily && term.options.fontSize === fontSize) return;
        // Letters are measured when the font is set, so one that comes with the page has to be loaded by then.
        document.fonts.load(`${fontSize}px ${fontFamily}`).catch(() => undefined).then(() => {
          if (disposed) return;
          Object.assign(term.options, shellFont());
          resize();
        }).catch(() => undefined);
      };
      const themeWatch = new MutationObserver(() => { term.options.theme = shellTheme(); followFont(); });
      themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-accent", "style"] });
      cleanup = () => {
        observer.disconnect(); themeWatch.disconnect(); typing.dispose();
        ws.onclose = null; ws.close(); term.dispose();
        socket.current = null;
      };
    }).catch((error: unknown) => setProblem(error instanceof Error ? error.message : String(error)));
    return () => { disposed = true; cleanup(); };
  }, [terminalId]);
  useEffect(() => {
    if (!active) return;
    const frame = requestAnimationFrame(() => shown());
    return () => cancelAnimationFrame(frame);
  }, [active]);
  const text = input?.text;
  const request = input?.request;
  useEffect(() => {
    if (!text) return;
    queued.current.push(text);
    flush();
  }, [text, request]);
  return <div className="shell-view" hidden={!active} data-testid="user-shell">
    {problem && <p className="form-error" role="alert">{problem}</p>}
    <div className="shell-host" ref={host} />
  </div>;
}
