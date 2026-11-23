import { Icon } from "../../ui/Icon";
import { useState } from "react";
import { DEFAULT_SHORTCUTS, keyCombination, readShortcuts, recordable, shortcutLabel, type Shortcut } from "../../../app/shortcuts";
import { useT } from "../../../i18n";
import { present, type Entry, type SectionContext } from "./entries";
import type { ControlProps } from "./fields";

export function shortcutEntries(ctx: SectionContext): Entry[] {
  return present([
    ctx.row("ui.shortcuts", { stacked: true, control: (props) => <ShortcutEditor {...props} /> }),
  ]);
}

function ShortcutEditor({ stored, disabled, apply }: ControlProps) {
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
    save(next);
  };
  return <div className="shortcut-editor">
    {names.map((name) => <div className="srow" key={name}>
      <span className="row-t">{tr(`web.shortcut.${name}`)}</span>
      <div className="row-ctl">
        {custom[name] && <button type="button" className="icon-button icon-btn" disabled={disabled}
          aria-label={tr("web.shortcut.reset", { name: tr(`web.shortcut.${name}`) })} onClick={() => reset(name)}>
          <Icon name="undo" size={14} />
        </button>}
        <button type="button" className="button kb-btn" disabled={disabled} onClick={() => {
          setRecording(name); setError("");
        }} onBlur={() => setRecording(null)} onKeyDown={(event) => {
          if (recording !== name || event.key === "Tab") return;
          event.preventDefault(); event.stopPropagation();
          if (event.key === "Escape") { setRecording(null); return; }
          const binding = keyCombination(event.nativeEvent);
          if (!recordable(binding)) return;
          if (names.some((other) => other !== name && active[other] === binding)) {
            setError(tr("web.shortcut.conflict")); return;
          }
          save({ ...custom, [name]: binding });
          setRecording(null);
        }}>
          {recording === name ? tr("web.shortcut.recording") : <kbd>{shortcutLabel(active[name])}</kbd>}
        </button>
      </div>
    </div>)}
    {error && <p className="settings-problem" role="alert">{error}</p>}
    <div className="srow"><span className="row-t">{tr("web.close")}</span><kbd>Esc</kbd></div>
    <div className="srow"><span className="row-t">{tr("web.interaction_mode")}</span><kbd>⇧Tab</kbd></div>
    <div className="srow"><span className="row-t">{tr("web.permission_required")}</span><kbd>1 / 2 / 3</kbd></div>
    {Object.keys(custom).length > 0 && <button type="button" className="button sbtn" disabled={disabled}
      onClick={() => { setError(""); save({}); }}>{tr("web.shortcut.reset_all")}</button>}
  </div>;
}
