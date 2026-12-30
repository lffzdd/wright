import { RowTip } from "./fields";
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
      <h3 className="set-sec-h">{tr(`web.shortcut.group.${name}`)}{hint && <RowTip text={hint} />}</h3>
    </div>
    {children}
  </section>;
}

function ShortcutRow({ label, error, children }: { label: string; error?: string; children: ReactNode }) {
  return <div className="shortcut-row-wrap">
    <div className="srow">
      <span className="row-t row-txt">{label}</span>
      <div className="row-ctl">{children}</div>
    </div>
    {error && <p className="shortcut-row-error" role="alert">{error}</p>}
  </div>;
}

function ShortcutEditor({ stored, disabled, apply, sendKey }: ControlProps & { sendKey: string }) {
  const tr = useT();
  const [recording, setRecording] = useState<Shortcut | null>(null);
  const [conflict, setConflict] = useState<{ target: Shortcut; text: string } | null>(null);
  const custom = readShortcuts(stored);
  const active = { ...DEFAULT_SHORTCUTS, ...custom };
  const names = Object.keys(DEFAULT_SHORTCUTS) as Shortcut[];
  const conflictWith = (target: Shortcut, next: string) => names.find((other) => other !== target && (
    active[other] === next || (other === "newSession" && !custom.newSession && next === "Mod+KeyN")
  ));
  const save = (next: Partial<Record<Shortcut, string>>) =>
    apply(Object.entries(next).map(([action, keys]) => `${action}=${keys}`));
  const reset = (name: Shortcut) => {
    const clash = conflictWith(name, DEFAULT_SHORTCUTS[name]);
    if (clash) {
      setConflict({ target: name, text: tr("web.shortcut.conflict_with", { name: tr(`web.shortcut.${clash}`) }) });
      return;
    }
    const next = { ...custom };
    delete next[name];
    setConflict(null);
    save(next);
  };
  const editableRow = (name: Shortcut) => {
    const label = tr(`web.shortcut.${name}`);
    const binding = active[name];
    const isRecording = recording === name;
    const resetLabel = tr("web.shortcut.reset", { name: label });
    return <ShortcutRow label={label} error={conflict?.target === name ? conflict.text : undefined} key={name}>
      {custom[name] && <button type="button" className="icon-button kb-reset" disabled={disabled}
        aria-label={resetLabel} data-tip={resetLabel} onClick={() => reset(name)}>
        <Icon name="undo" size={14} />
      </button>}
      <button type="button"
        className={`button kb-btn${isRecording ? " rec" : ""}${custom[name] ? " custom" : ""}`}
        aria-label={`${label}: ${isRecording ? tr("web.shortcut.recording") : shortcutKeycaps(binding).join(" ")}`}
        disabled={disabled}
        onClick={(event) => {
          event.currentTarget.focus();
          setRecording(name);
          setConflict(null);
        }}
        onBlur={() => setRecording(null)}
        onKeyDown={(event) => {
          if (!isRecording || event.key === "Tab") return;
          event.preventDefault(); event.stopPropagation();
          if (event.key === "Escape") { setRecording(null); return; }
          const next = keyCombination(event.nativeEvent);
          if (!recordable(next)) return;
          const clash = conflictWith(name, next);
          if (clash) {
            setConflict({ target: name, text: tr("web.shortcut.conflict_with", { name: tr(`web.shortcut.${clash}`) }) });
            return;
          }
          setConflict(null);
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
      onClick={() => { setConflict(null); save({}); }}><Icon name="undo" size={14} />{tr("web.shortcut.reset_all")}</button>}
  </div>;
}
