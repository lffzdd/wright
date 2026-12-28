import { useState, type FormEvent, type ReactNode } from "react";
import { Icon } from "../../ui/Icon";
import { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import { isImeComposing } from "../../ui/keyboard";
import { Tag } from "../capability";
import type { SecretsState } from "./resources";

/**
 * Set, replace or remove one API key in the system keychain or ~/.wright/.env. The field is
 * write-only and clears after each save. Saved provider keys have a masked preview.
 */
export function SecretControl({ name, secrets, onChanged, inline = false, busy = false, onRecheck }: {
  name: string;
  secrets: SecretsState;
  onChanged?: (value: string | null) => void;
  /** With no key yet, the field shows at once instead of behind a "Set" button. */
  inline?: boolean;
  busy?: boolean;
  onRecheck?: () => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [revealed, setRevealed] = useState(false);
  const secret = secrets.data?.secrets.find((item) => item.name === name);
  if (!secret) return null;
  const { source, preview, unreadable } = secret;
  const recheck = onRecheck && <button type="button" className="button sbtn" disabled={busy} onClick={onRecheck}>
    <Icon name="retry" size={12} />{tr("web.providers.check_again")}
  </button>;
  if (source === "env") {
    return <span className="secret-control">
      {inline && <code className="prov-key-mask">{name}</code>}
      <Tag>{tr("web.secret.set_outside")}</Tag>
      {recheck}
    </span>;
  }
  const save = async (next: string | null) => {
    const ok = await secrets.set(name, next);
    if (!ok) return;
    setValue("");
    setEditing(false);
    setRevealed(false);
    onChanged?.(next);
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim()) save(value).catch(() => undefined);
  };
  const remove = async () => {
    if (!await confirmDialog({ title: tr("web.secret.remove_confirm", { name }), danger: true })) return;
    await save(null);
  };
  const missing = source === "missing";
  if (editing || (inline && missing)) {
    const close = () => { setEditing(false); setValue(""); setRevealed(false); };
    return <form className="secret-control editing" onSubmit={submit}>
      <span className="secret-field">
        <Icon name="key" size={14} />
        <input type={revealed ? "text" : "password"} autoComplete="off" data-lpignore="true" spellCheck={false}
          aria-label={tr("web.secret.value_for", { name })} placeholder={tr("web.secret.paste")} value={value}
          autoFocus={editing} onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (isImeComposing(event)) return;
            if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
          }} />
        <button type="button" className="secret-reveal" aria-label={tr(revealed ? "web.secret.hide" : "web.secret.show")}
          onClick={() => setRevealed(!revealed)}>
          <Icon name={revealed ? "eyeOff" : "eye"} size={14} />
        </button>
      </span>
      <button type="submit" className="button primary" disabled={busy}>{tr(inline ? "web.secret.save_verify" : "web.secret.save")}</button>
      {!(inline && missing) && <button type="button" className="text-button" onClick={close}>{tr("web.cancel")}</button>}
    </form>;
  }
  if (missing) {
    return <span className="secret-control">
      <button type="button" className="button" onClick={() => setEditing(true)}>{tr("web.secret.set")}</button>
    </span>;
  }
  return <span className={`secret-control${inline ? " saved" : ""}`}>
    {inline && <code className="prov-key-mask" aria-hidden="true">{preview ?? "••••••••"}</code>}
    {unreadable
      ? <Tag tone="warning">{tr("web.secret.unreadable")}</Tag>
      : <Tag tone="ok">{tr(source === "keychain" ? "web.secret.in_keychain" : "web.secret.in_file")}</Tag>}
    {recheck}
    <button type="button" className="text-button" disabled={busy} onClick={() => setEditing(true)}>{tr("web.secret.replace")}</button>
    <button type="button" className={inline ? "text-button danger" : "text-button"}
      onClick={() => { remove().catch(() => undefined); }}>{tr("web.secret.remove")}</button>
  </span>;
}

/** A settings row for one key: its variable name, what it is for, and the control. */
export function SecretRow({ name, title, hint, secrets, onChanged, status }: {
  name: string;
  title?: string;
  hint?: string;
  secrets: SecretsState;
  onChanged?: (value: string | null) => void;
  /** Shown beside the title, such as whether the provider is ready. */
  status?: ReactNode;
}) {
  return <div className="settings-row srow secret-row" data-secret={name}>
    <div className="runtime-meta row-txt">
      <span className="settings-label row-t">{title ?? name}{status}</span>
      {title && <code className="runtime-key">{name}</code>}
      {hint && <p className="hint">{hint}</p>}
    </div>
    <SecretControl name={name} secrets={secrets} onChanged={onChanged} />
  </div>;
}
