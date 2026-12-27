import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { PermissionRuleRow, SettingScope } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { isImeComposing } from "../../ui/keyboard";
import { Select } from "../../ui/Select";
import { Switch } from "../capability";
import { Field } from "../shared";
import type { PermissionDefaultsState } from "./resources";

type Effect = PermissionRuleRow["effect"];
type MatchKind = "command" | "read" | "write" | "custom";

const ALLOW_KINDS = ["file", "directory", "command", "network"] as const;
const MATCH_KINDS: MatchKind[] = ["command", "read", "write", "custom"];

function formatRulePattern(kind: MatchKind, raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed || kind === "custom" || /^[a-z_]+\(.*\)$/.test(trimmed)) return trimmed;
  const prefix = kind === "command" ? "shell" : kind;
  return `${prefix}(${trimmed})`;
}

export function PermissionRuleForm({ effect, permissions, hasProject, onDone }: {
  effect: Effect;
  permissions: PermissionDefaultsState;
  hasProject: boolean;
  onDone: () => void;
}) {
  if (effect === "allow") {
    return <AllowRuleForm permissions={permissions} hasProject={hasProject} onDone={onDone} />;
  }
  return <RestrictRuleForm effect={effect} permissions={permissions} hasProject={hasProject} onDone={onDone} />;
}

function RestrictRuleForm({ effect, permissions, hasProject, onDone }: {
  effect: "ask" | "deny";
  permissions: PermissionDefaultsState;
  hasProject: boolean;
  onDone: () => void;
}) {
  const tr = useT();
  const [kind, setKind] = useState<MatchKind>("command");
  const [text, setText] = useState("");
  const [scope, setScope] = useState<SettingScope>(hasProject ? "project" : "user");
  const [pending, setPending] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    const pattern = formatRulePattern(kind, text);
    if (!pattern) return;
    setPending(true);
    try {
      if (await permissions.addRule({ effect, scope, text: pattern })) onDone();
    } finally {
      setPending(false);
    }
  };
  return <form className="rule-form" aria-busy={pending} onSubmit={(event) => { submit(event).catch(() => undefined); }}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault(); event.stopPropagation(); onDone();
    }}>
    <div className={`rule-form-grid${hasProject ? "" : " single"}`}>
      <div className="dialog-field">
        <span>{tr("web.permissions.match_kind")}</span>
        <Select className="field-select" ariaLabel={tr("web.permissions.match_kind")} value={kind} matchWidth
          onChange={(next) => setKind(next as MatchKind)}
          options={MATCH_KINDS.map((value) => ({ value, label: tr(`web.permissions.match.${value}`) }))} />
      </div>
      {hasProject && <div className="dialog-field">
        <span>{tr("web.permissions.add_scope")}</span>
        <Select className="field-select" ariaLabel={tr("web.permissions.add_scope")} value={scope} matchWidth
          onChange={(next) => setScope(next as SettingScope)}
          options={(["project", "user"] as SettingScope[]).map((value) => ({
            value, label: tr(`web.permissions.scope.${value}`),
          }))} />
      </div>}
    </div>
    <Field label={tr("web.permissions.add_rule")}>
      <input className="mono-input" aria-label={tr("web.permissions.add_rule")} autoFocus
        placeholder={tr(`web.permissions.match.${kind}.example`)} value={text} spellCheck={false}
        onChange={(event) => setText(event.target.value)} />
    </Field>
    <div className="provider-form-actions">
      <button type="button" className="button sbtn" disabled={pending} onClick={onDone}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary" disabled={pending || !text.trim()}>
        <Icon name="plus" size={14} />{tr("web.permissions.add")}
      </button>
    </div>
  </form>;
}

function AllowRuleForm({ permissions, hasProject, onDone }: {
  permissions: PermissionDefaultsState;
  hasProject: boolean;
  onDone: () => void;
}) {
  const tr = useT();
  const [kind, setKind] = useState("file");
  const [target, setTarget] = useState("");
  const [write, setWrite] = useState(false);
  const [scope, setScope] = useState<SettingScope>(hasProject ? "project" : "user");
  const [pending, setPending] = useState(false);
  const fileResource = kind === "file" || kind === "directory";
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    const cleaned = target.trim();
    if (!cleaned) return;
    const operations = write ? ["file_read", "file_write"] : ["file_read"];
    setPending(true);
    try {
      const confirmed = await confirmDialog({
        title: tr("web.permissions.allow_confirm"),
        message: [cleaned, tr(`web.grant_kind.${kind}`), tr(`web.grant_group.${scope}`),
          fileResource ? operations.map((operation) => tr(`web.operation.${operation}`)).join(", ")
            : tr(`web.permissions.allow_${kind}_help`)].join(" · "),
        danger: true,
      });
      const resource: Record<string, unknown> = { kind };
      if (kind === "command") resource.command = cleaned;
      else if (kind === "network") resource.host = cleaned;
      else Object.assign(resource, { path: cleaned, operations });
      if (confirmed && await permissions.addAllow(scope, resource)) onDone();
    } finally {
      setPending(false);
    }
  };
  return <form className="rule-form" aria-busy={pending} onSubmit={(event) => void submit(event)}
    onKeyDown={(event) => {
      if (isImeComposing(event) || event.key !== "Escape") return;
      event.preventDefault(); event.stopPropagation(); onDone();
    }}>
    <div className={`rule-form-grid${hasProject ? "" : " single"}`}>
      <div className="dialog-field">
        <span>{tr("web.permissions.allow_resource")}</span>
        <Select className="field-select" ariaLabel={tr("web.permissions.allow_resource")} value={kind} matchWidth
          onChange={setKind}
          options={ALLOW_KINDS.map((value) => ({ value, label: tr(`web.grant_kind.${value}`) }))} />
      </div>
      {hasProject && <div className="dialog-field">
        <span>{tr("web.permissions.add_scope")}</span>
        <Select className="field-select" ariaLabel={tr("web.permissions.add_scope")} value={scope} matchWidth
          onChange={(next) => setScope(next as SettingScope)}
          options={(["project", "user"] as SettingScope[]).map((value) => ({
            value, label: tr(`web.permissions.scope.${value}`),
          }))} />
      </div>}
    </div>
    <Field label={tr(fileResource ? "web.permissions.allow_path" : "web.permissions.add_rule")}>
      <input className="mono-input" autoFocus
        aria-label={tr(fileResource ? "web.permissions.allow_path" : "web.permissions.add_rule")}
        placeholder={tr(`web.permissions.allow_${kind}_example`)} value={target} spellCheck={false}
        onChange={(event) => setTarget(event.target.value)} />
    </Field>
    <div className="provider-form-actions">
      {fileResource && <label className="allow-write">
        <Switch label={tr("web.operation.file_write")} checked={write} onChange={setWrite} />
        <span>{tr("web.permissions.allow_write")}</span>
      </label>}
      <button type="button" className="button sbtn" disabled={pending} onClick={onDone}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary" disabled={pending || !target.trim()}>
        <Icon name="plus" size={14} />{tr("web.permissions.add")}
      </button>
    </div>
  </form>;
}
