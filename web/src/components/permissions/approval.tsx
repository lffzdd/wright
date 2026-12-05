/**
 * Permission approval card.
 *
 * The person has to answer one question quickly: "may Wright do this?".
 * So the card leads with a plain sentence and the exact target, shows only
 * the facts that change the answer (outside the project, network, deletes,
 * package installs), and offers three decisions in one row:
 *
 *   Allow once · Allow <the narrowest useful rule> for this session · Deny
 *
 * Every other remembered rule the server offers stays one click away under
 * "More options", as a plain list. Choices are always server option IDs;
 * the card never invents an authority the server did not offer.
 */
import { Icon } from "../ui/Icon";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { present, t, useT } from "../../i18n";
import type { Interaction } from "../../types";
import { useShellReadiness } from "./useShellReadiness";
import { Select } from "../ui/Select";
import { commandRuleDetails, commandRuleLabel, networkRuleLabel } from "./permission-resource";

type Choice = NonNullable<Interaction["choices"]>[number];
type Action = "shell" | "network" | "http" | "file_write" | "file_read" | "tool";

/** Reasons that only restate "this needs approval" add nothing to the card. */
const GENERIC_REASONS = new Set(["permission.needs_approval", ""]);
/** Flags already implied by the action sentence. */
const IMPLIED_FLAGS = new Set(["reads_files", "writes_files", "executes_shell", "network_read"]);

function actionOf(interaction: Interaction): Action {
  const tool = interaction.tool_name || "";
  const operation = interaction.operation || "";
  // A running sandboxed command asks to reach a host through the egress proxy.
  if (operation === "network_connect") return "network";
  if (tool === "shell" || tool === "execute_command") return "shell";
  if (interaction.http_target || tool === "http_request") return "http";
  if (operation.includes("file_write") || ["write", "edit", "write_file", "edit_file"].includes(tool)) return "file_write";
  if (operation.includes("file_read") || ["read", "grep", "glob", "ls", "read_file", "list_directory"].includes(tool)) return "file_read";
  return "tool";
}

function targetOf(interaction: Interaction, action: Action): string {
  if (action === "shell") return interaction.command || interaction.subject || "";
  if (action === "network") return interaction.subject || "";
  if (action === "http" && interaction.http_target) return `${interaction.http_method || "GET"} ${interaction.http_target}`;
  if (interaction.targets?.length) return [...new Set(interaction.targets)].join("\n");
  return interaction.subject || interaction.tool_name || "";
}

/** Show paths inside the project relative to it; keep everything else whole. */
export function displayPath(path: string, root?: string): string {
  if (!root || !path) return path;
  const base = root.replace(/[\\/]+$/, "");
  if (path === base) return ".";
  if (path.startsWith(`${base}/`) || path.startsWith(`${base}\\`)) return path.slice(base.length + 1);
  return path;
}

function operationsLabel(choice: Choice): string {
  const ops = choice.operations ?? [];
  if (ops.includes("file_write")) return t("web.approval.ops_write");
  if (ops.includes("file_read")) return t("web.approval.ops_read");
  return "";
}

/** One readable line for a remembered rule: what, where, and for how long. */
export function describeChoice(choice: Choice, root?: string): string {
  const kind = choice.resource_kind;
  const lifetime = t(`web.approval.lifetime.${choice.lifetime || "session"}`);
  if (kind === "directory") {
    return t("web.approval.rule_directory", { ops: operationsLabel(choice), path: `${displayPath(choice.scope, root)}/`, lifetime });
  }
  if (kind === "file") {
    return t("web.approval.rule_file", { ops: operationsLabel(choice), path: displayPath(choice.scope, root), lifetime });
  }
  if (kind === "shell") {
    const [command] = choice.scope.split(" · ");
    return t("web.approval.rule_shell", { command: command || choice.scope, lifetime });
  }
  if (kind === "command") return `${commandRuleLabel(choice.resource ?? {}, choice.scope)} · ${lifetime}`;
  if (kind === "sandbox_network") {
    return t("web.approval.rule_sandbox_network", { lifetime });
  }
  if (kind === "network_host") {
    const resource = choice.resource ?? {};
    const host = String(resource.host ?? choice.scope);
    const port = Number(resource.port ?? 0);
    const authority = port ? (host.includes(":") ? `[${host}]:${port}` : `${host}:${port}`) : host;
    return t("web.approval.rule_network_host", { host: authority, lifetime });
  }
  if (kind === "network") {
    // Scope from older prompts includes the method; structured resources keep
    // that method separate from the URL so authority is readable at a glance.
    const target = choice.scope.replace(/^[A-Z]+(?:, [A-Z]+)* /, "");
    return `${networkRuleLabel(choice.resource ?? {}, target)} · ${lifetime}`;
  }
  if (kind === "tool") return t("web.approval.rule_tool", { tool: choice.resource?.tool_name || choice.scope, lifetime });
  return `${choice.label} · ${lifetime}`;
}

/**
 * The one remembered rule worth a button of its own: session-scoped, and the
 * folder rather than the single file when the file is inside the project.
 */
export function quickChoice(choices: Choice[], outsideScope: boolean, network = false): Choice | undefined {
  const session = choices.filter((choice) => choice.lifetime === "session");
  const host = session.find((choice) => choice.resource_kind === "network_host");
  if (host) return host;
  if (network) {
    return session.find((choice) => choice.resource_kind === "sandbox_network");
  }
  const prefix = session.find((choice) => choice.resource_kind === "command" && choice.resource?.command_match === "argv_prefix");
  if (prefix) return prefix;
  const executable = session.find((choice) => choice.resource_kind === "command" && choice.resource?.command_match === "executable");
  if (executable) return executable;
  const origin = session.find((choice) => choice.resource_kind === "network" && choice.resource?.path_match !== "exact");
  if (origin) return origin;
  if (!outsideScope) {
    const folder = session.find((choice) => choice.resource_kind === "directory" && choice.operations?.includes("file_write"))
      ?? session.find((choice) => choice.resource_kind === "directory");
    if (folder) return folder;
  }
  return session.find((choice) => choice.resource_kind === "file" && !choice.operations?.includes("file_write"))
    ?? session.find((choice) => choice.resource_kind === "file")
    ?? session[0];
}

function directoryGroup(choice: Choice): string {
  if (choice.resource_kind !== "directory") return "";
  return `${choice.lifetime || "session"}:${choice.operations?.includes("file_write") ? "write" : "read"}`;
}

/** Directory choices by lifetime and access, in the server's nearest-first order. */
export function directoryLevels(choices: Choice[]): Record<string, Choice[]> {
  const groups: Record<string, Choice[]> = {};
  for (const choice of choices) {
    const key = directoryGroup(choice);
    if (key) (groups[key] ??= []).push(choice);
  }
  return groups;
}

const LIFETIME_ORDER: Record<string, number> = { session: 0, project: 1, user: 2 };
const KIND_ORDER: Record<string, number> = { file: 0, directory: 1, sandbox_network: 2, shell: 3, command: 4, network: 5, tool: 6 };

/** Narrow and short-lived first: the list reads from least to most authority. */
function rank(choice: Choice): number {
  const lifetime = LIFETIME_ORDER[choice.lifetime || "session"] ?? 3;
  const kind = KIND_ORDER[choice.resource_kind || ""] ?? 4;
  const writes = choice.operations?.includes("file_write") ? 1 : 0;
  return lifetime * 100 + kind * 10 + writes;
}

function sentence(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

/**
 * Number keys answer the card only after it has been up this long, so a digit
 * typed in the composer just as the card takes focus cannot approve anything.
 */
export const DIGIT_ARM_MS = 600;

function isMac(): boolean {
  return typeof navigator !== "undefined" && /Mac/i.test(navigator.platform);
}

export function PermissionApproval({ sessionId, interaction, respond, root, compact = false }: {
  sessionId: string;
  interaction: Interaction;
  respond: (requestId: string, answer: unknown) => boolean | Promise<boolean>;
  root?: string;
  compact?: boolean;
}) {
  const tr = useT();
  const headingId = useId();
  const [submitting, setSubmitting] = useState("");
  const [error, setError] = useState("");
  const [more, setMore] = useState(false);
  const [showGlobal, setShowGlobal] = useState(false);
  const [picked, setPicked] = useState("");
  const [network, setNetwork] = useState(false);
  const [copied, setCopied] = useState(false);
  const sending = useRef(false);
  const card = useRef<HTMLElement>(null);
  const armedAt = useRef(0);

  const action = actionOf(interaction);
  const target = targetOf(interaction, action);
  const shownTarget = action === "file_read" || action === "file_write"
    ? target.split("\n").map((line) => displayPath(line, root)).join("\n")
    : target;
  const risks = interaction.risk_flags ?? [];
  const outsideScope = risks.includes("path_outside_scope") || interaction.reason_code === "permission.outside_scope";
  const elevated = interaction.risk_level === "elevated";
  const host = interaction.execution_mode === "host";
  const shell = useShellReadiness(sessionId, action === "shell" && !host);
  const shellBlocked = action === "shell" && !host && shell.status?.available !== true;

  const choices = useMemo(() => interaction.choices ?? [], [interaction.choices]);
  const deny = choices.find((choice) => choice.id === "deny");
  const once = choices.find((choice) => choice.id === "allow_once");
  const onceNetwork = host ? undefined : choices.find((choice) => choice.id === "allow_once_network");
  const remembered = useMemo(
    () => choices.filter((choice) => !["deny", "allow_once", "allow_once_network"].includes(choice.id)),
    [choices],
  );
  const quick = quickChoice(remembered, outsideScope, network);
  // Each lifetime and access offers the target's directory and a few above it;
  // they share one row and a picker, nearest first.
  const levels = useMemo(() => directoryLevels(remembered), [remembered]);
  const [levelPick, setLevelPick] = useState<Record<string, string>>({});
  const shownLevel = (choice: Choice) => {
    const key = directoryGroup(choice);
    return !key || (levelPick[key] ?? levels[key]?.[0]?.id) === choice.id;
  };
  const listed = remembered
    .filter((choice) => (showGlobal || choice.lifetime !== "user") && shownLevel(choice))
    .sort((a, b) => rank(a) - rank(b));
  const hasGlobal = remembered.some((choice) => choice.lifetime === "user");
  // Saving a project or all-project rule always requires selecting it.
  const defaultPick = quick;
  const selected = remembered.find((choice) => choice.id === picked && !(network && choice.resource_kind !== "sandbox_network")) ?? defaultPick;

  const reasonCode = interaction.reason_code || "";
  // The "outside this project" badge already says what outside_scope would.
  const reason = risks.includes("recursive_delete")
    ? t("web.scope_note.recursive_delete")
    : GENERIC_REASONS.has(reasonCode) || (outsideScope && reasonCode === "permission.outside_scope")
      ? "" : present(reasonCode, interaction.reason_params, interaction.reason ?? "");
  const badges = [
    ...(outsideScope ? ["path_outside_scope"] : []),
    ...risks.filter((flag) => !IMPLIED_FLAGS.has(flag) && flag !== "path_outside_scope"),
  ];

  useEffect(() => {
    armedAt.current = Date.now() + DIGIT_ARM_MS;
    if (!compact) card.current?.focus({ preventScroll: true });
  }, [interaction.request_id, compact]);

  const choose = (choiceId: string) => {
    if (sending.current) return;
    if (shellBlocked && choiceId !== "deny") return;
    sending.current = true;
    setSubmitting(choiceId);
    setError("");
    const failed = () => {
      sending.current = false;
      setSubmitting("");
      const kept = choiceId === "deny" ? t("permission.choice.deny") : choiceId === "allow_once" ? t("web.allow_once") : describeChoice(choices.find((choice) => choice.id === choiceId) ?? { id: choiceId, label: choiceId, scope: "", persistence: "" }, root);
      setError(`${t("web.decision_failed")}${t("web.kept_choice", { choice: kept })}`);
    };
    Promise.resolve(respond(interaction.request_id, choiceId)).then((accepted) => {
      if (accepted === false) failed();
    }).catch(failed);
  };
  const onceId = network && onceNetwork ? onceNetwork.id : once?.id;
  const busy = Boolean(submitting);
  const label = (id: string | undefined, text: string) => submitting && submitting === id ? tr("web.submitting") : text;
  // These details describe the remembered rule, so they sit with its button, not under the target.
  const quickDetails = quick?.resource_kind === "command"
    ? `${commandRuleDetails(quick.resource ?? {})} ${tr(host ? "web.approval.host_command_boundary" : "web.approval.command_boundary")}`
    : quick?.resource_kind === "directory" ? tr("web.approval.directory_recursive") : "";
  const quickNote = quickDetails && tr("web.approval.quick_note", { details: quickDetails });
  const longRule = Boolean(quick) && describeChoice(quick as Choice, root).length > 56;
  const quickShown = Boolean(quick) && (!network || quick?.resource_kind === "sandbox_network");
  const sessionButton = quick && quickShown && <button type="button" className={`perm-choice session btn ${longRule ? "long" : ""}`} disabled={busy || shellBlocked} onClick={() => choose(quick.id)} title={describeChoice(quick, root)}>
    {label(quick.id, tr("web.approval.allow_quick", { rule: describeChoice(quick, root) }))}<kbd>2</kbd>
  </button>;

  return <div className="tl-indent">
    <section
      ref={card}
      className={`approval-card perm${elevated ? " elevated" : ""}${compact ? " pm-pend" : ""}`}
      role="alert"
      aria-labelledby={headingId}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.target instanceof HTMLElement && event.target.closest("input,select,textarea")) return;
        if (event.key === "Escape" && deny) { event.preventDefault(); choose(deny.id); }
        if (event.altKey && event.key === "Enter" && onceId) { event.preventDefault(); choose(onceId); }
        if (!event.altKey && !event.metaKey && !event.ctrlKey && !event.repeat && /^[123]$/.test(event.key) && Date.now() >= armedAt.current) {
          const id = event.key === "1" ? onceId : event.key === "2" ? (quickShown ? quick?.id : undefined) : deny?.id;
          if (id) { event.preventDefault(); choose(id); }
        }
      }}
    >
      <header className={`approval-head perm-head${compact ? " pm-pend-h" : ""}`}>
        {compact ? <span className="wdot" aria-hidden="true" /> : <Icon name="shield" className="approval-icon" />}
        <h3 id={headingId}>{compact ? tr("web.approval.headline") : tr(`web.approval.ask.${action}`, { tool: interaction.tool_name || "" })}</h3>
        {interaction.tool_name && <span className="tool-tag mono">{interaction.tool_name}</span>}
        {!compact && <span className="hint-k">{tr("web.approval.digit_hint")}</span>}
      </header>

      <div className="approval-body">
        <div className={`approval-target perm-cmd ${action === "shell" ? "is-command" : ""}`}>
          {action === "shell" && <span className="approval-prompt pr" aria-hidden="true">$ </span>}
          <code className="perm-target" title={target}>{shownTarget}</code>
          <button type="button" className="icon-button approval-copy" aria-label={tr("web.copy_target")} onClick={() => {
            navigator.clipboard?.writeText(target).then(() => { setCopied(true); window.setTimeout(() => setCopied(false), 1200); }).catch(() => undefined);
          }}>{copied ? <Icon name="check" size={12} strokeWidth={2.2} /> : <Icon name="copy" size={12} />}</button>
        </div>
        {action === "network" && interaction.command && <p className="approval-meta">{tr("web.approval.network_from", { command: interaction.command })}</p>}
        {action === "network" && <p className="approval-meta">{tr("web.approval.network_host_note")}</p>}
        {action === "shell" && interaction.cwd && displayPath(interaction.cwd, root) !== "." && <p className="approval-meta">{tr("web.approval.in_folder", { path: displayPath(interaction.cwd, root) })}</p>}
        {action === "shell" && host && <p className="approval-warn">{tr("web.execution.host_help")}</p>}
        {action === "shell" && !host && Boolean(interaction.sandbox_readable?.length) && <div className="sandbox-scope">
          <span title={tr("web.sandbox.scope_note")}>{tr("web.sandbox.scope_short", { paths: interaction.sandbox_readable!.map((path) => displayPath(path, root)).join(", ") })}</span>
        </div>}

        {interaction.preview && <details className="permission-preview approval-preview" open={action === "file_write"}>
          <summary>{tr("web.content_preview")}</summary>
          <pre>{interaction.preview}</pre>
          {interaction.preview_truncated && <p role="status" className="hint">{tr("web.preview_truncated")}</p>}
        </details>}

        {reason && <p className="perm-why">{reason}</p>}

        {badges.length > 0 && <div className="approval-facts">
          {badges.map((flag) => <span key={flag} className={`approval-badge ${flag === "path_outside_scope" || flag.includes("delete") ? "warn" : ""}`}>{tr(`web.risk_flag.${flag}`)}</span>)}
        </div>}

        {action === "shell" && shellBlocked && <div className="shell-readiness" role="status">
          <strong>{shell.status ? tr(`web.sandbox.${shell.status.state}`) : tr(shell.checked ? "web.sandbox.unavailable" : "web.sandbox.checking")}</strong>
          {shell.status?.detail && <small>{shell.status.detail}</small>}
          {shell.error && <p className="form-error" role="alert">{shell.error}</p>}
          <p>{tr("web.sandbox.approval_hint")}</p>
          {shell.status?.platform === "win32" && shell.status.state !== "initializing" && <button type="button" className="button" disabled={Boolean(shell.busy) || busy} onClick={() => void shell.initialize()}>{tr("web.sandbox.initialize")}</button>}
          {shell.error && <button type="button" className="text-button" disabled={Boolean(shell.busy)} onClick={shell.refresh}>{tr("web.sandbox.refresh")}</button>}
        </div>}

        {onceNetwork && <label className="approval-toggle">
          <input type="checkbox" checked={network} onChange={(event) => setNetwork(event.target.checked)} disabled={busy || shellBlocked} />
          <Icon name="globe" size={13} />
          <span>{tr("web.approval.with_network")}<small>{tr("web.approval.with_network_hint")}</small></span>
        </label>}

        {error && <p className="form-error" role="alert">{error}</p>}
        <small className="audit-note">{tr("web.audit_recorded")}</small>
      </div>

      <footer className="approval-actions perm-actions">
        {once && <button type="button" className="perm-choice primary btn primary" disabled={busy || shellBlocked} onClick={() => onceId && choose(onceId)}>
          <Icon name="check" size={13} strokeWidth={2.2} />{label(onceId, tr(network ? "web.allow_once_network" : action === "network" ? "web.approval.allow_for_command" : "web.allow_once"))}<kbd title={isMac() ? "⌥↵" : "Alt+Enter"}>1</kbd>
        </button>}
        {!longRule && sessionButton}
        {deny && <button type="button" className="perm-choice deny btn ghost danger" disabled={busy} onClick={() => choose(deny.id)}>
          <Icon name="x" size={12} />{label(deny.id, tr("permission.choice.deny"))}<kbd title="Esc">3</kbd>
        </button>}
        {remembered.length > 0 && <button type="button" className="text-button perm-more" aria-expanded={more} onClick={() => setMore((value) => !value)}>
          {tr(more ? "web.approval.fewer_options" : "web.approval.more_options")}
        </button>}
        {longRule && sessionButton}
        {quickNote && (!network || quick?.resource_kind === "sandbox_network") && <small className="approval-quick-note">{quickNote}</small>}
      </footer>

      {more && <div className="approval-more">
        {network && <p className="hint" role="status">{tr("web.network_remember_sandbox")}</p>}
        <fieldset disabled={busy}>
          <legend>{tr("web.approval.remember_legend")}</legend>
          {listed.map((choice) => {
            const blocked = network && choice.resource_kind !== "sandbox_network";
            return <label key={choice.id} className={`approval-option ${choice.lifetime === "user" ? "global" : ""}`}>
            <input type="radio" name={`remember-${interaction.request_id}`} checked={selected?.id === choice.id} disabled={blocked} onChange={() => setPicked(choice.id)} />
            <span>{sentence(describeChoice(choice, root))}
              {choice.resource_kind === "directory" && (levels[directoryGroup(choice)]?.length ?? 0) > 1 && <><br />
                <Select className="approval-level" ariaLabel={tr("web.approval.directory_level")} value={choice.id} disabled={busy} onChange={(next) => {
                  const key = directoryGroup(choice);
                  setLevelPick((current) => ({ ...current, [key]: next }));
                  setPicked(next);
                }} options={levels[directoryGroup(choice)].map((level) => ({ value: level.id, label: `${displayPath(level.scope, root)}/` }))} /></>}
              {choice.resource_kind === "directory" && <><br /><small>{tr("web.approval.directory_recursive")}</small></>}
              {choice.resource_kind === "sandbox_network" && <><br /><small>{tr("web.approval.sandbox_network_details")}</small></>}
              {(choice.resource_kind === "command" || choice.resource_kind === "shell") && <><br /><small>
                {choice.resource_kind === "command" && `${commandRuleDetails(choice.resource ?? {})} `}
                {tr(host ? "web.approval.host_command_boundary" : "web.approval.command_boundary")}
              </small></>}
              {choice.resource_kind === "tool" && <><br /><small>{tr("web.approval.tool_operations", { operations: (choice.operations ?? []).map((operation) => tr(`web.operation.${operation}`)).join(", ") })}</small></>}
            </span>
          </label>;
          })}
        </fieldset>
        <div className="approval-more-actions">
          {hasGlobal && <button type="button" className="text-button" onClick={() => {
            if (showGlobal && selected?.lifetime === "user") setPicked("");
            setShowGlobal(!showGlobal);
          }}>{tr(showGlobal ? "web.approval.hide_global" : "web.approval.show_global")}</button>}
          {selected?.lifetime === "user" && <small className="approval-warn">{tr("web.cross_project")}</small>}
          <button type="button" className="button primary" disabled={busy || shellBlocked || !selected || (network && selected.resource_kind !== "sandbox_network")} onClick={() => selected && choose(selected.id)}>
            {tr("web.remember_allow")}
          </button>
        </div>
      </div>}
    </section>
  </div>;
}
