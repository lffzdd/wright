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
import { canAutoFocusCard, isEditableTarget, isImeComposing } from "../ui/keyboard";
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState } from "react";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { present, useT } from "../../i18n";
import type { Interaction } from "../../types";
import { useShellReadiness } from "./useShellReadiness";
import { Select } from "../ui/Select";
import { PublicationSummary } from "./PublicationSummary";
import { Expandable } from "../cards/StructuredOutput";
import { DiffBody } from "../cards/ToolBodies";
import { shownTool } from "../cards/toolKinds";
import { SubagentBadge } from "../timeline/SubagentBadge";
import { useDelegationTitle } from "../timeline/subagentIndex";
import { commandRuleDetails } from "./permission-resource";
import {
  DIGIT_ARM_MS, IMPLIED_FLAGS, LONG_RULE, actionOf, approvalReason, describeChoice, directoryGroup, directoryLevels,
  displayPath,
  isMac, keptChoiceLabel, mayNeedNetwork, quickChoice, quickLabel,
  quickRuleDetails, rank, sentence, targetOf, USER_SITE, type Choice,
} from "./approvalChoices";

/** Longer changes start folded: the answers should stay in view. */
const CHANGE_ROWS = 40;
/** Whether a change needs its own scrolling; a few lines simply show. */
const isLong = (diff: string) => diff.split("\n").length > 8;

export { DIGIT_ARM_MS, describeChoice, displayPath, quickChoice } from "./approvalChoices";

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
  const { copied, copy } = useCopyFeedback(1200);
  const sending = useRef(false);
  const card = useRef<HTMLElement>(null);
  const armedAt = useRef(0);

  const action = actionOf(interaction);
  const target = targetOf(interaction, action);
  const delegation = interaction.tool_name === "spawn_agent";
  const delegationTitle = useDelegationTitle(interaction.subject ?? "");
  const batch = interaction.choices?.find((choice) => choice.id === "allow_once_batch");
  const tasks = batch?.resource?.tasks ?? [];
  let ask = tr(`web.approval.ask.${action}`, { tool: interaction.tool_name || "" });
  if (batch) ask = tr("web.approval.ask.subagents", { count: tasks.length });
  else if (interaction.publication) ask = tr(`permission.publication.ask_${interaction.publication.kind}`);
  else if (delegation) ask = tr("web.approval.ask.subagent");
  // Only this command: the session itself stays in the sandbox.
  const leavesSandbox = interaction.reason_code === "permission.outside_sandbox";
  if (leavesSandbox) ask = tr("web.approval.ask.outside_sandbox");
  if (interaction.reason_code === USER_SITE) ask = tr("web.approval.ask.user_site");
  const shownTarget = ["file_read", "file_write", "image"].includes(action)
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
  // Most commands never touch the network; for them the option waits under More options.
  const networkUp = Boolean(onceNetwork) && mayNeedNetwork(interaction);
  const remembered = useMemo(
    () => choices.filter((choice) => !["deny", "allow_once", "allow_once_network", "allow_once_batch"].includes(choice.id)),
    [choices],
  );
  const quick = quickChoice(remembered, outsideScope, network);
  // Each lifetime and access offers the target's directory and a few above it;
  // they share one row and a picker, nearest first.
  const levels = useMemo(() => directoryLevels(remembered), [remembered]);
  const [levelPick, setLevelPick] = useState<Record<string, string>>({});
  const shownLevel = (choice: Choice) => {
    const key = directoryGroup(choice);
    if (!key) return true;
    // The suggested folder is the one already selected, so its row has to show it.
    const suggested = quick && directoryGroup(quick) === key ? quick.id : levels[key]?.[0]?.id;
    return (levelPick[key] ?? suggested) === choice.id;
  };
  const listed = remembered
    .filter((choice) => (showGlobal || choice.lifetime !== "user") && shownLevel(choice))
    .sort((a, b) => rank(a) - rank(b));
  const hasGlobal = remembered.some((choice) => choice.lifetime === "user");
  // Saving a project or all-project rule always requires selecting it.
  const defaultPick = quick;
  const usable = (choice: Choice) => !network || choice.resource_kind === "sandbox_network";
  const selected = remembered.find((choice) => choice.id === picked && usable(choice)) ?? defaultPick;

  const reason = approvalReason(interaction, risks, outsideScope);
  const memory = present(interaction.private_memory?.code, interaction.private_memory?.params, "");
  // A push or pull request shows all it does, so flags would only repeat it.
  const badges = interaction.publication ? [] : [
    ...(outsideScope ? ["path_outside_scope"] : []),
    ...risks.filter((flag) => !IMPLIED_FLAGS.has(flag) && !(delegation && flag === "starts_agent_execution") && flag !== "path_outside_scope"),
  ];

  useEffect(() => {
    armedAt.current = Date.now() + DIGIT_ARM_MS;
    if (!compact && canAutoFocusCard()) card.current?.focus({ preventScroll: true });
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
      const kept = keptChoiceLabel(choiceId, choices, root);
      setError(`${tr("web.decision_failed")}${tr("web.kept_choice", { choice: kept })}`);
    };
    Promise.resolve(respond(interaction.request_id, choiceId)).then((accepted) => {
      if (accepted === false) failed();
    }).catch(failed);
  };
  const onceId = network && onceNetwork ? onceNetwork.id : once?.id;
  const busy = Boolean(submitting);
  const label = (id: string | undefined, text: string) => submitting && submitting === id ? tr("web.submitting") : text;
  // These details describe the remembered rule, so they sit with its button, not under the target.
  const quickDetails = quickRuleDetails(quick, host);
  const quickNote = quickDetails && tr("web.approval.quick_note", { details: quickDetails });
  const quickText = quick ? quickLabel(quick, root) : "";
  const longRule = quickText.length > LONG_RULE;
  const quickShown = Boolean(quick) && (!network || quick?.resource_kind === "sandbox_network");
  const sessionButton = quick && quickShown && <button type="button"
    className={`perm-choice session${longRule ? " long" : ""}`} disabled={busy || shellBlocked}
    onClick={() => choose(quick.id)} title={quick.resource_kind === "command" ? quick.scope : describeChoice(quick, root)}>
    {label(quick.id, tr("web.approval.allow_quick", { rule: quickText }))}<kbd>2</kbd>
  </button>;

  // Digits answer in button order: allow once, the quick rule or the whole batch, deny.
  const digitChoices: Record<string, string | undefined> = {
    1: onceId, 2: quickShown ? quick?.id : batch?.id, 3: deny?.id,
  };
  const onGlobalApprovalKey = useEffectEvent((event: KeyboardEvent) => {
    if (compact || event.defaultPrevented || isImeComposing(event)) return;
    // The side conversation can wait in a panel tab that is not shown: nobody agrees to what they cannot see.
    if (card.current?.closest("[hidden], [inert]")) return;
    if (!event.altKey || event.key !== "Enter" || !onceId) return;
    const inCardCheckbox = event.target instanceof HTMLInputElement
      && event.target.type === "checkbox"
      && Boolean(card.current?.contains(event.target));
    if (isEditableTarget(event.target) && !inCardCheckbox) return;
    event.preventDefault();
    event.stopPropagation();
    choose(onceId);
  });
  useEffect(() => {
    if (compact) return undefined;
    const listen = (event: KeyboardEvent) => onGlobalApprovalKey(event);
    window.addEventListener("keydown", listen, true);
    return () => window.removeEventListener("keydown", listen, true);
  }, [compact]);
  const copyTarget = () => { void copy(target); };
  const readsOpenly = Boolean(interaction.sandbox_reads_openly);
  const sandboxPaths = ((readsOpenly ? interaction.sandbox_writable : interaction.sandbox_readable) ?? [])
    .map((path) => displayPath(path, root))
    .map((path) => path === "." ? tr("web.sandbox.this_project") : path)
    // The session's own folder, as core/temp_files.py names it.
    .map((path) => /[\\/]wright-[^\\/]+[\\/]sessions[\\/][^\\/]+$/.test(path) ? tr("web.sandbox.temporary") : path);
  const networkToggle = onceNetwork && <label className="approval-toggle">
    <input type="checkbox" checked={network} onChange={(event) => setNetwork(event.target.checked)} disabled={busy || shellBlocked} />
    <Icon name="globe" size={13} />
    <span>{tr("web.approval.with_network")}<small>{tr("web.approval.with_network_hint")}</small></span>
  </label>;
  let onceText = "web.allow_once";
  if (network) onceText = "web.allow_once_network";
  else if (action === "network") onceText = "web.approval.allow_for_command";
  return <div className="tl-indent">
    <section
      ref={card}
      className={`approval-card perm${elevated ? " elevated" : ""}${compact ? " pm-pend" : ""}`}
      role="alert"
      aria-labelledby={headingId}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        const inCheckbox = event.target instanceof HTMLInputElement && event.target.type === "checkbox";
        if (event.altKey && event.key === "Enter" && onceId && (!isEditableTarget(event.target) || inCheckbox)) {
          event.preventDefault();
          event.stopPropagation();
          choose(onceId);
          return;
        }
        if (event.target instanceof HTMLElement && event.target.closest("input,select,textarea")) return;
        if (event.key === "Escape" && deny && Date.now() >= armedAt.current) {
          event.preventDefault();
          event.stopPropagation();
          choose(deny.id);
        }
        const plain = !event.altKey && !event.metaKey && !event.ctrlKey && !event.repeat;
        if (plain && /^[123]$/.test(event.key) && Date.now() >= armedAt.current) {
          const id = digitChoices[event.key];
          if (id) { event.preventDefault(); choose(id); }
        }
      }}
    >
      <header className={`approval-head perm-head${compact ? " pm-pend-h" : ""}`} title={tr("web.audit_recorded")}>
        {compact ? <span className="wdot" aria-hidden="true" /> : <Icon name="shield" className="approval-icon" />}
        <h3 id={headingId}>{compact ? tr("web.approval.headline") : ask}</h3>
        {interaction.tool_name && <span className="tool-tag mono">{shownTool(interaction.tool_name)}</span>}
        {!compact && <span className="hint-k">{tr("web.approval.digit_hint")}</span>}
      </header>

      <div className="approval-body">
        {/* First: a long request scrolls, and this must not start out of sight. */}
        {memory && <p className="approval-memory">{memory}</p>}
        {interaction.agent_task_id && <SubagentBadge taskId={interaction.agent_task_id} />}
        {batch && <ol className="approval-tasks">{tasks.map((task, index) => <li key={index}>{task}</li>)}</ol>}
        {batch && <p className="hint">{tr("web.approval.first_of_batch")}</p>}
        {!batch && delegation && delegationTitle && <strong className="approval-delegation">{delegationTitle}</strong>}
        {interaction.publication && <PublicationSummary publication={interaction.publication} />}
        {interaction.command_note && <p className="approval-note">
          {tr("web.approval.command_note", { note: interaction.command_note })}
        </p>}
        {!batch && !interaction.publication && <div className={`approval-target perm-cmd ${action === "shell" ? "is-command" : ""}`}>
          {action === "shell" && <span className="approval-prompt pr" aria-hidden="true">$ </span>}
          <Expandable><code className="perm-target" title={target}>{shownTarget}</code></Expandable>
          <button type="button" className="icon-button approval-copy" aria-label={tr("web.copy_target")}
            onClick={copyTarget}>{copied ? <Icon name="check" size={12} strokeWidth={2.2} /> : <Icon name="copy" size={12} />}</button>
        </div>}
        {action === "network" && interaction.command && <p className="approval-meta">{tr("web.approval.network_from", { command: interaction.command })}</p>}
        {action === "network" && <p className="approval-meta">{tr("web.approval.network_host_note")}</p>}
        {action === "shell" && interaction.cwd && displayPath(interaction.cwd, root) !== "." && <p className="approval-meta">{tr("web.approval.in_folder", { path: displayPath(interaction.cwd, root) })}</p>}
        {action === "shell" && host && !leavesSandbox && <p className="approval-warn">{tr("web.execution.host_help")}</p>}
        {action === "shell" && !host && sandboxPaths.length > 0 && <div className="sandbox-scope">
          <span title={tr(readsOpenly ? "web.sandbox.open_note" : "web.sandbox.scope_note")}>{tr(readsOpenly ? "web.sandbox.open_short" : "web.sandbox.scope_short", { paths: sandboxPaths.join(", ") })}</span>
        </div>}

        {interaction.change?.diff && <div className={`approval-change tool-card-body${isLong(interaction.change.diff) ? " long" : ""}`}>
          <DiffBody text={interaction.change.diff} path={shownTarget} limit={CHANGE_ROWS} />
        </div>}
        {interaction.change?.diff_truncated && <p role="status" className="hint">{tr("web.preview_truncated")}</p>}
        {interaction.preview && !interaction.publication && <details className="permission-preview approval-preview" open={action === "file_write"}>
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

        {networkUp && networkToggle}

        {error && <p className="form-error" role="alert">{error}</p>}
      </div>

      <footer className="approval-actions perm-actions">
        {once && <button type="button" className="perm-choice primary" disabled={busy || shellBlocked} onClick={() => onceId && choose(onceId)}>
          <Icon name="check" size={13} strokeWidth={2.2} />{label(onceId, tr(onceText))}
          <kbd title={isMac() ? "⌥↵" : "Alt+Enter"}>1</kbd>
        </button>}
        {!longRule && sessionButton}
        {batch && <button type="button" className="perm-choice session" disabled={busy} onClick={() => choose(batch.id)}>
          {label(batch.id, tr("web.approval.allow_batch", { count: tasks.length }))}{!quickShown && <kbd>2</kbd>}
        </button>}
        {deny && <button type="button" className="perm-choice deny" disabled={busy} onClick={() => choose(deny.id)}>
          <Icon name="x" size={12} />{label(deny.id, tr("permission.choice.deny"))}<kbd title="Esc">3</kbd>
        </button>}
        {remembered.length > 0 && <button type="button" className="text-button perm-more" aria-expanded={more} onClick={() => setMore((value) => !value)}>
          {tr(more ? "web.approval.fewer_options" : "web.approval.more_options")}
        </button>}
        {longRule && sessionButton}
        {quickNote && !more && (!network || quick?.resource_kind === "sandbox_network") && <small className="approval-quick-note">{quickNote}</small>}
      </footer>

      {more && <div className="approval-more">
        {!networkUp && networkToggle}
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
                {[
                  choice.resource_kind === "command" ? commandRuleDetails(choice.resource ?? {}) : "",
                  tr(host ? "web.approval.host_command_boundary" : "web.approval.command_boundary"),
                ].filter(Boolean).join(" ")}
              </small></>}
              {choice.resource_kind === "tool" && !choice.resource?.tool_name?.startsWith("mcp__") && <><br /><small>{tr("web.approval.tool_operations", { operations: (choice.operations ?? []).map((operation) => tr(`web.operation.${operation}`)).join(", ") })}</small></>}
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
