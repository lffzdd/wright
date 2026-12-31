import { Question } from "@phosphor-icons/react";
import { Icon } from "../../ui/Icon";
import { useState, type ReactNode } from "react";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import type { RuntimeSetting, SettingScope } from "../../../types";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Switch } from "../capability";
import { FoldRow } from "./FoldRow";
import { useDraft } from "./useDraft";
import { display, fileValue } from "./useRuntimeSettings";
import { Tag } from "../../ui/Tag";

/** What every row needs from the page. */
export type FieldContext = {
  save: (key: string, value: unknown, scope: SettingScope) => Promise<boolean>;
  showKeys: boolean;
  /** A project is open, so project-safe keys can be set for it alone. */
  hasProject: boolean;
};

export type ControlProps = {
  label: string;
  stored: unknown;
  disabled: boolean;
  apply: (value: unknown) => void;
  actions: MenuEntry[];
};

/** The label of a key, falling back to the server's description for the hint. */
export function useSettingText(item: RuntimeSetting): { label: string; hint: string } {
  const tr = useT();
  const hintKey = `web.setting.${item.key}.hint`;
  return {
    label: tr(`web.setting.${item.key}`),
    hint: tr(hintKey) === hintKey ? item.description : tr(hintKey),
  };
}

/**
 * What a row says besides its name, for the few where not knowing it could cost something: text that goes to
 * somebody else, a protection that is loosened, words to write oneself. The others keep it behind a "?".
 */
const SAID = /^(auto_mode\.(environment|allow|block|never)|(mcp|hooks)\.trust_project|sandbox\.(egress|shared_tmp|package_registries|local_servers)|(voice|images)\.model|(knowledge|memory)\.\w+_model|keys\.storage|tools\..+)$/;

/** The "?" behind the name of a row. */
export function RowTip({ text }: { text: string }) {
  return <button type="button" className="row-tip" aria-label={text} data-tip={text} data-tip-click="">
    <Question size={14} aria-hidden="true" /></button>;
}

/** The file a row starts editing: the project's when it already sets the key. */
function initialScope(item: RuntimeSetting, hasProject: boolean): SettingScope {
  const projectSet = item.project_value !== null && item.project_value !== undefined;
  return hasProject && item.scopes.includes("project") && projectSet ? "project" : "user";
}

/**
 * One setting: label, hint, control, and a menu for the less common moves
 * (set it for this project only, go back to the user value, reset). A value
 * from the environment locks the row; the page header lists every such key.
 */
export function SettingRow({
  item, ctx, control, fold, stacked = false, dim = false, problem, advice, confirm,
  showMenu = true, showHeading = true, showHint = true, resetInControl = false, children,
}: {
  item: RuntimeSetting;
  ctx: FieldContext;
  /** Replaces the default control for this kind. */
  control?: (props: ControlProps) => ReactNode;
  /** Full-width control below the text instead of beside it. */
  stacked?: boolean;
  /** Keeps the row to one line, with these words about what is stored, until it is opened. */
  fold?: (stored: unknown) => string;
  /** Inactive because another setting makes this one have no effect. */
  dim?: boolean;
  /** A blocking problem with the effective value, such as a model no session can reach. */
  problem?: string;
  advice?: string;
  /** Asked before a value is written; false keeps the old one. */
  confirm?: (value: unknown) => Promise<boolean>;
  showMenu?: boolean;
  showHeading?: boolean;
  /** False where the label says it all; a search still finds the hint. */
  showHint?: boolean;
  resetInControl?: boolean;
  children?: ReactNode;
}) {
  const tr = useT();
  const { label, hint } = useSettingText(item);
  const [scope, setScope] = useState<SettingScope>(() => initialScope(item, ctx.hasProject));
  const canScopeProject = item.scopes.includes("project");
  const projectSafe = ctx.hasProject && canScopeProject;
  const locked = item.env_override;
  const editable = item.scopes.includes(scope) && !locked;
  const stored = fileValue(item, scope);
  const isSet = stored !== null && stored !== undefined;
  const write = (value: unknown, target: SettingScope = scope) => {
    ctx.save(item.key, value, target).catch(() => undefined);
  };
  const apply = (value: unknown) => {
    const next = scope === "user" && value === item.default ? null : value;
    if (!confirm || next === null) { write(next); return; }
    confirm(next).then((ok) => { if (ok) write(next); }).catch(() => undefined);
  };
  const projectSet = item.project_value !== null && item.project_value !== undefined;
  const actions = canScopeProject ? rowMenu({
    tr, projectSafe, scope, isSet: isSet && editable && !resetInControl, projectSet, locked, setScope, write,
  }) : [];
  const body = control
    ? control({ label, stored, disabled: !editable || dim, apply, actions })
    : <SettingControl item={item} label={label} stored={stored} disabled={!editable || dim} apply={apply} />;
  const menu = showMenu && actions.length > 0 ? <div className="settings-row-tools">
    <MenuButton label={tr("web.settings.row.more", { name: label })} items={actions}>
      <Icon name="dots" size={16} />
    </MenuButton>
  </div> : null;
  // Editing one file while the other decides: say what is in effect.
  const elsewhere = !locked && item.source !== scope && item.source !== "default";
  const said = SAID.test(item.key);
  const projectTag = scope === "project" && <Tag tone="accent">{tr("web.settings.row.this_project")}</Tag>;
  const meta = <div className="runtime-meta row-txt">
    {showHeading && !fold && <span className="settings-label row-t">
      {label}
      {showHint && hint && !said && <RowTip text={hint} />}
      {projectTag}
    </span>}
    {showHeading && showHint && hint && (said || fold) && <p className="hint">{hint}</p>}
    {advice && <p className="role-warn"><Icon name="alert" size={12} />{advice}</p>}
    {(ctx.showKeys || elsewhere) && <div className="settings-status">
      {ctx.showKeys && <code className="runtime-key">{item.key}</code>}
      {elsewhere && <span className="hint">{tr(`web.settings.row.in_use_${item.source}`, { value: display(item.value) || tr("web.runtime.empty") })}</span>}
    </div>}
    {locked && <p className="settings-locked-note">
      <Icon name="key" size={12} />
      <span>{tr("web.settings.locked_note", { name: item.env_set ?? item.env.join(" / ") })}</span>
    </p>}
    {problem && <p className="settings-problem" role="note">{tr("web.runtime.problem", { message: problem })}</p>}
  </div>;
  if (fold) {
    return <FoldRow name={label} tag={projectTag} says={fold(stored)} side={menu} setting={item.key}>
      {meta}{body}</FoldRow>;
  }
  const rowClass = `settings-row srow runtime-row${stacked ? " stacked" : ""}${children ? " stack" : ""}${dim ? " dim" : ""}`;
  if (stacked) {
    return <div className={rowClass} data-setting={item.key}>
      <div className="row-top">{meta}{menu}</div>
      <div className="runtime-control row-ctl">{body}</div>
      {children}
    </div>;
  }
  const ctl = <div className="runtime-control row-ctl">
    {menu}
    {body}
  </div>;
  return <div className={rowClass} data-setting={item.key}>
    {children ? <div className="row-top">{meta}{ctl}</div> : <>{meta}{ctl}</>}
    {children}
  </div>;
}

function rowMenu({ tr, projectSafe, scope, isSet, projectSet, locked, setScope, write }: {
  tr: ReturnType<typeof useT>;
  projectSafe: boolean;
  scope: SettingScope;
  isSet: boolean;
  projectSet: boolean;
  locked: boolean;
  setScope: (scope: SettingScope) => void;
  write: (value: unknown, target?: SettingScope) => void;
}): MenuEntry[] {
  if (locked) return [];
  const items: MenuEntry[] = [];
  if (projectSafe && scope === "user") {
    items.push({ label: tr("web.settings.row.project_only"), hint: tr("web.settings.row.project_only_hint"), onSelect: () => setScope("project") });
  }
  if (projectSafe && scope === "project") {
    items.push({
      label: tr("web.settings.row.use_user"),
      onSelect: () => { if (projectSet) write(null, "project"); setScope("user"); },
    });
  }
  if (isSet) items.push({ label: tr("web.runtime.reset"), onSelect: () => write(null) });
  return items;
}

function SettingControl({ item, label, stored, disabled, apply }: {
  item: RuntimeSetting;
  label: string;
  stored: unknown;
  disabled: boolean;
  apply: (value: unknown) => void;
}) {
  const tr = useT();
  if (item.kind === "bool") {
    const checked = typeof stored === "boolean" ? stored : Boolean(item.value);
    return <Switch label={label} checked={checked} disabled={disabled} onChange={apply} />;
  }
  if (item.kind === "choice") {
    const current = typeof stored === "string" ? stored : display(item.value);
    const options = item.choices.map((choice) => ({ value: choice, label: choiceLabel(tr, item.key, choice) }));
    return <Select className={`field-select${options.every(({ label: text }) => isShort(text)) ? " short" : ""}`}
      ariaLabel={label} disabled={disabled} value={current} align="end" matchWidth onChange={apply} options={options} />;
  }
  return <TextSetting item={item} label={label} stored={stored} disabled={disabled} apply={apply} />;
}

/** Fits the narrow width that numbers and a few letters have; Chinese takes twice the room. */
export function isShort(text: string): boolean {
  return [...text].reduce((sum, char) => sum + (char > "\u2e80" ? 2 : 1), 0) <= 9;
}

export function choiceLabel(tr: ReturnType<typeof useT>, key: string, choice: string): string {
  const name = `web.setting.choice.${key}.${choice}`;
  return tr(name) === name ? choice : tr(name);
}

export function TextSetting({ item, label, stored, disabled, apply, prefix, suffix, placeholder: customPlaceholder }: {
  item: RuntimeSetting;
  label: string;
  stored: unknown;
  disabled: boolean;
  apply: (value: unknown) => void;
  prefix?: string;
  suffix?: string;
  placeholder?: string;
}) {
  const tr = useT();
  const number = item.kind === "int";
  // What nothing stands for, such as "No limit", and what counts while nobody chose a number.
  const zeroKey = `web.setting.${item.key}.zero`;
  const zero = tr(zeroKey) === zeroKey ? "0" : tr(zeroKey);
  const inEffect = number ? stored ?? item.value ?? item.default : stored;
  const saved = number && inEffect === 0 ? zero : display(inEffect);
  const [draft, setDraft] = useDraft(saved);
  const commit = () => {
    const text = draft.trim();
    if (text === saved) return;
    if (number && text === "0" && inEffect === 0) { setDraft(saved); return; }
    if (!text) { apply(null); return; }
    apply(number && /^-?\d+$/.test(text) ? Number(text) : text);
  };
  const placeholder = customPlaceholder ?? (display(item.value) || display(item.default) || tr("web.runtime.empty"));
  const field = <input aria-label={label}
    inputMode={number ? "numeric" : undefined}
    value={draft} placeholder={placeholder} disabled={disabled} spellCheck={false}
    className={item.kind === "path" ? "mono-input" : undefined}
    onFocus={number ? (event) => event.target.select() : undefined}
    onChange={(event) => setDraft(event.target.value)}
    onBlur={commit}
    onKeyDown={(event) => {
      if (isImeComposing(event)) return;
      if (event.key === "Enter") { event.preventDefault(); commit(); }
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setDraft(saved); }
    }} />;
  if (!prefix && !suffix) return field;
  const word = draft === zero && zero !== "0";
  return <span className={`inp-g${number ? " short" : ""}`}>
    {prefix && !word && <span className="pfx">{prefix}</span>}
    {field}
    {suffix && !word && <span className="sfx">{suffix}</span>}
  </span>;
}

/** USD per million tokens, without trailing zeros. */
export function formatUsd(value: number): string {
  return `$${Number(value.toFixed(4))}`;
}
