import { Icon } from "../../ui/Icon";
import { useState, type ReactNode } from "react";
import {
  DEFAULT_SHORTCUTS, keyCombination, readShortcuts, recordable, shortcutKeycaps, type Shortcut,
} from "../../../app/shortcuts";
import { useT } from "../../../i18n";
import { present, type Entry, type SectionContext } from "./entries";
import type { ControlProps } from "./fields";

export function shortcutEntries(ctx: SectionContext): Entry[] {
  const sendKey = ctx.runtime.item("ui.send_key")?.value === "mod" ? "Mod+Enter" : "Enter";
  const setting = ctx.runtime.item("ui.shortcuts");
  return present([
    ctx.row("ui.shortcuts", {
      stacked: true, showHeading: false, resetInControl: true,
      control: (props) => <ShortcutEditor
        {...props} stored={setting?.env_override ? setting.value : props.stored} sendKey={sendKey} />,
    }),
  ]);
}

function Keycaps({ binding }: { binding: string }) {
  return shortcutKeycaps(binding).map((key, index) => <kbd key={index}>{key}</kbd>);
}

function ShortcutGroup({ name, hint, children }: { name: string; hint?: string; children: ReactNode }) {
  const tr = useT();
  return <section className="set-sec">
    <div className="settings-group-head">
      <h3 className="set-sec-h">{tr(`web.shortcut.group.${name}`)}</h3>
      {hint && <p className="hint">{hint}</p>}
    </div>
    {children}
  </section>;
}

function ShortcutRow({ label, children }: { label: string; children: ReactNode }) {
  return <div className="srow">
    <span className="row-t row-txt">{label}</span>
    <div className="row-ctl">{children}</div>
  </div>;
}

function ShortcutEditor({ stored, disabled, apply, sendKey }: ControlProps & { sendKey: string }) {
  const tr = useT();
  const [recording, setRecording] = useState<Shortcut | null>(null);
  const [error, setError] = useState("");
  const custom = readShortcuts(stored);
  const active = { ...DEFAULT_SHORTCUTS, ...custom };
  const names = Object.keys(DEFAULT_SHORTCUTS) as Shortcut[];
  const save = (next: Partial<Record<Shortcut, string>>) =>
    apply(Object.entries(next).map(([action, keys]) => `${action}=${keys}`));
  const reset = (name: Shortcut) => {
    if (names.some((other) => other !== name && active[other] === DEFAULT_SHORTCUTS[name])) {
      setError(tr("web.shortcut.conflict"));
      return;
    }
    const next = { ...custom };
    delete next[name];
    setError("");
    save(next);
  };
  const editableRow = (name: Shortcut) => {
    const label = tr(`web.shortcut.${name}`);
    const binding = active[name];
    const isRecording = recording === name;
    return <ShortcutRow label={label} key={name}>
      {custom[name] && <button type="button" className="icon-button kb-reset" disabled={disabled}
        aria-label={tr("web.shortcut.reset", { name: label })} onClick={() => reset(name)}>
        <Icon name="undo" size={14} />
      </button>}
      <button type="button"
        className={`button kb-btn${isRecording ? " rec" : ""}${custom[name] ? " custom" : ""}`}
        aria-label={`${label}: ${isRecording ? tr("web.shortcut.recording") : shortcutKeycaps(binding).join(" ")}`}
        disabled={disabled}
        onClick={(event) => {
          event.currentTarget.focus();
          setRecording(name);
          setError("");
        }}
        onBlur={() => setRecording(null)}
        onKeyDown={(event) => {
          if (!isRecording || event.key === "Tab") return;
          event.preventDefault(); event.stopPropagation();
          if (event.key === "Escape") { setRecording(null); return; }
          const next = keyCombination(event.nativeEvent);
          if (!recordable(next)) return;
          if (names.some((other) => other !== name && active[other] === next)) {
            setError(tr("web.shortcut.conflict")); return;
          }
          setError("");
          save({ ...custom, [name]: next });
          setRecording(null);
        }}>
        {isRecording ? tr("web.shortcut.recording") : <Keycaps binding={binding} />}
      </button>
    </ShortcutRow>;
  };
  const fixedRow = (label: string, binding: string) => <ShortcutRow label={tr(label)}>
    <span className="kb-fixed"><Keycaps binding={binding} /></span>
  </ShortcutRow>;
  return <div className="shortcut-editor">
    {error && <p className="settings-problem" role="alert">{error}</p>}
    <ShortcutGroup name="general" hint={tr("web.shortcut.hint")}>
      {editableRow("palette")}
      {editableRow("settings")}
      {editableRow("newSession")}
      {fixedRow("web.close", "Esc")}
    </ShortcutGroup>
    <ShortcutGroup name="view">
      {editableRow("sidebar")}
      {editableRow("inspector")}
      {editableRow("terminal")}
      {editableRow("aside")}
    </ShortcutGroup>
    <ShortcutGroup name="composer">
      {fixedRow("web.setting.ui.send_key", sendKey)}
      {fixedRow("web.interaction_mode", "Shift+Tab")}
    </ShortcutGroup>
    <ShortcutGroup name="running">
      {fixedRow("web.stop", "Mod+Period")}
      {fixedRow("web.allow_once", "Alt+Enter")}
      {fixedRow("permission.choice.deny", "Esc")}
    </ShortcutGroup>
    {Object.keys(custom).length > 0 && <button type="button" className="button sbtn kb-reset-all" disabled={disabled}
      onClick={() => { setError(""); save({}); }}><Icon name="undo" size={14} />{tr("web.shortcut.reset_all")}</button>}
  </div>;
}
