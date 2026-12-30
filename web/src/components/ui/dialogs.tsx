import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { isImeComposing, trapTabKey } from "./keyboard";

/** An extra choice under the message; it reports every change. */
export type CheckOption = { label: string; initial: boolean; onChange: (checked: boolean) => void };
type ConfirmOptions = {
  title: string; message?: string; body?: ReactNode; confirmLabel?: string; danger?: boolean; check?: CheckOption;
  cancelLabel?: string;
  /** A third way out. The dialog then counts as dismissed. */
  other?: { label: string; onSelect: () => void };
};
type PromptOptions = {
  title: string; message?: string; initial?: string; placeholder?: string; confirmLabel?: string;
};

type Request =
  | { id: number; kind: "confirm"; options: ConfirmOptions; resolve: (value: boolean) => void }
  | { id: number; kind: "prompt"; options: PromptOptions; resolve: (value: string | null) => void };

let current: Request | null = null;
let nextId = 0;
let hosts = 0;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

function cancel(request: Request) {
  if (request.kind === "confirm") request.resolve(false);
  else request.resolve(null);
}

function open(request: Request) {
  if (current) cancel(current);
  current = request;
  emit();
}

function settle(value: boolean | string | null) {
  const request = current;
  current = null;
  emit();
  if (!request) return;
  if (request.kind === "confirm") request.resolve(Boolean(value));
  else request.resolve(typeof value === "string" ? value : null);
}

/** In-app replacement for `window.confirm`. Resolves `false` when dismissed. */
export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
  // Components rendered without the app shell (unit tests, isolated previews) keep working.
  if (!hosts) return Promise.resolve(window.confirm([options.title, options.message].filter(Boolean).join("\n\n")));
  return new Promise((resolve) => open({ id: ++nextId, kind: "confirm", options, resolve }));
}

/** In-app replacement for `window.prompt`. Resolves `null` when dismissed. */
export function promptDialog(options: PromptOptions): Promise<string | null> {
  if (!hosts) return Promise.resolve(window.prompt([options.title, options.message].filter(Boolean).join("\n\n"), options.initial ?? ""));
  return new Promise((resolve) => open({ id: ++nextId, kind: "prompt", options, resolve }));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Mount once in the app shell; it renders whichever dialog is open. */
export function DialogHost() {
  const request = useSyncExternalStore(subscribe, () => current);
  useEffect(() => {
    hosts += 1;
    return () => {
      hosts -= 1;
      if (!hosts && current) { cancel(current); current = null; emit(); }
    };
  }, []);
  if (!request) return null;
  return <SmallDialog key={request.id} request={request} />;
}

export function DialogCheck({ option }: { option: CheckOption }) {
  return <label className="small-dialog-check">
    <input type="checkbox" defaultChecked={option.initial} onChange={(event) => option.onChange(event.target.checked)} />
    <span>{option.label}</span>
  </label>;
}

function SmallDialog({ request }: { request: Request }) {
  const tr = useT();
  const { options } = request;
  const prompt = request.kind === "prompt" ? request.options : null;
  const [value, setValue] = useState(prompt?.initial ?? "");
  const formRef = useRef<HTMLFormElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const cancelBtn = useRef<HTMLButtonElement>(null);
  const confirm = useRef<HTMLButtonElement>(null);
  const restore = useRef<Element | null>(document.activeElement);
  const asked = request.kind === "confirm" ? request.options : null;
  const other = asked?.other;
  const danger = request.kind === "confirm" && Boolean(request.options.danger);
  useEffect(() => {
    if (field.current) { field.current.focus(); field.current.select(); }
    else if (danger) cancelBtn.current?.focus();
    else confirm.current?.focus();
    const previous = restore.current;
    return () => { if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, [danger]);
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (request.kind === "prompt") {
      if (!value.trim()) return;
      settle(value);
    } else settle(true);
  };
  return <div className="small-dialog-backdrop" onPointerDown={(event) => { if (event.target === event.currentTarget) settle(request.kind === "prompt" ? null : false); }}>
    <form
      ref={formRef}
      className="small-dialog"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="small-dialog-title"
      aria-describedby={options.message || (request.kind === "confirm" && request.options.body) ? "small-dialog-message" : undefined}
      onSubmit={submit}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(formRef.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); settle(request.kind === "prompt" ? null : false); }
      }}
    >
      <h2 id="small-dialog-title">{options.title}</h2>
      {request.kind === "confirm" && request.options.body
        ? <div id="small-dialog-message" className="small-dialog-body">{request.options.body}</div>
        : options.message && <p id="small-dialog-message">{options.message}</p>}
      {prompt && <input ref={field} aria-label={options.title} value={value} placeholder={prompt.placeholder}
        onChange={(event) => setValue(event.target.value)} />}
      {request.kind === "confirm" && request.options.check && <DialogCheck option={request.options.check} />}
      <div className="small-dialog-actions">
        <button ref={cancelBtn} type="button" className="button" onClick={() => settle(request.kind === "prompt" ? null : false)}>{asked?.cancelLabel ?? tr("web.cancel")}</button>
        {other && <button type="button" className="button" onClick={() => { other.onSelect(); settle(false); }}>{other.label}</button>}
        <button ref={confirm} type="submit" className={`button ${danger ? "danger-solid" : "primary"}`} disabled={Boolean(prompt) && !value.trim()}>{options.confirmLabel ?? tr("web.confirm")}</button>
      </div>
    </form>
  </div>;
}
