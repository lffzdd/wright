import { Icon } from "../../ui/Icon";
import { useRef, useState, type ReactNode } from "react";
import { useCopyFeedback } from "../../../app/useCopyFeedback";
import { useT } from "../../../i18n";
import type { CatalogModelInfo, ChatGPTView, ProviderStatus } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { isImeComposing } from "../../ui/keyboard";
import type { SectionContext } from "./entries";
import { useChatGPTSignIn, type ProviderActions } from "./providers";
import { ProviderModels, type Availability } from "./ProviderModels";
import { SecretControl } from "./SecretField";

/**
 * An open provider row, laid out like Loom: a notice, then labelled rows for the
 * API key and base URL, the ChatGPT sign-in and the models.
 */
export function ProviderDetails({ provider, models, ctx, actions, availability, checking, onRefresh }: {
  provider: ProviderStatus; models: CatalogModelInfo[]; ctx: SectionContext; actions: ProviderActions;
  availability: Availability; checking: boolean; onRefresh: () => void;
}) {
  const tr = useT();
  if (!provider.enabled) return <div className="prov-body">
    <p className="prov-empty">{tr("web.providers.disabled_hint")}</p>
    {!provider.builtin && <RemoveProvider provider={provider} actions={actions} />}
  </div>;
  const ready = provider.status === "ready";
  const local = provider.id === "ollama";
  let endpointHint = "web.providers.custom_endpoint_hint";
  if (local) endpointHint = "web.providers.ollama_endpoint_hint";
  else if (provider.builtin) endpointHint = "web.providers.endpoint_hint";
  return <div className="prov-body">
    {provider.status === "key_refused" && <RefusedNotice provider={provider} ctx={ctx} checking={checking} onRetry={onRefresh} />}
    {provider.key_env && <KvRow label={tr("web.providers.api_key")}
      hint={provider.key_set ? undefined : tr("web.providers.foot_hint")}>
      <SecretControl name={provider.key_env} secrets={ctx.secrets} inline busy={checking}
        onRecheck={provider.key_set && ready && !local ? onRefresh : undefined} onChanged={(next) => {
          if (next || (provider.sign_in === "chatgpt" && ctx.runtime.view?.chatgpt?.connected)) onRefresh();
          else void ctx.runtime.reload();
        }} />
    </KvRow>}
    <KvRow label={tr("web.providers.base_url")} hint={tr(endpointHint)}>
      <EndpointField key={provider.base_url ?? ""} provider={provider} actions={actions} />
      {(local || (ready && !provider.key_env)) && <button type="button" className="button sbtn"
        disabled={checking || !provider.base_url} onClick={onRefresh}>
        <Icon name="retry" size={13} />{tr(local ? "web.providers.detect" : "web.providers.refresh")}
      </button>}
    </KvRow>
    {provider.sign_in === "chatgpt" && <KvRow label={tr("web.models.chatgpt")}>
      <ChatGPTLine chatgpt={ctx.runtime.view?.chatgpt} provider={provider} ctx={ctx} onSignedIn={onRefresh} />
      {ready && !provider.key_set && provider.key_env && <button type="button" className="button sbtn"
        disabled={checking} onClick={onRefresh}>
        <Icon name="retry" size={12} />{tr("web.providers.check_again")}
      </button>}
    </KvRow>}
    <ProviderModels provider={provider} models={models} availability={availability} checking={checking}
      ctx={ctx}
      onManualModels={(manual_models) => actions.update(provider.id, { manual_models })} />
    {!provider.builtin && <RemoveProvider provider={provider} actions={actions} />}
  </div>;
}

/** One labelled row of the open provider: a fixed label column, then its controls and an optional hint. */
function KvRow({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <div className="prov-kv">
    <span className="prov-kv-l">{label}</span>
    <div className="prov-kv-r">{children}</div>
    {hint && <p className="prov-kv-hint">{hint}</p>}
  </div>;
}

/** The base URL, always editable like Loom's field: it saves when left or on Enter; Escape reverts without saving. */
function EndpointField({ provider, actions }: { provider: ProviderStatus; actions: ProviderActions }) {
  const tr = useT();
  const current = provider.base_url ?? "";
  const [value, setValue] = useState(current);
  const sent = useRef(current);
  const reverted = useRef(false);
  const commit = () => {
    if (reverted.current) { reverted.current = false; return; }
    const next = value.trim();
    if (!next || next === sent.current) { setValue(sent.current); return; }
    sent.current = next;
    actions.update(provider.id, { base_url: next }).catch(() => undefined);
  };
  return <input className="prov-field-input" value={value} spellCheck={false} placeholder="https://…/v1"
    autoFocus={provider.needs_base_url && !current}
    aria-label={tr("web.providers.endpoint_for", { name: provider.name })}
    onChange={(event) => setValue(event.target.value)} onBlur={commit}
    onKeyDown={(event) => {
      if (isImeComposing(event)) return;
      if (event.key === "Enter") { event.currentTarget.blur(); return; }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        reverted.current = true;
        setValue(sent.current);
        event.currentTarget.blur();
      }
    }} />;
}

/** Remove a provider the person added. */
function RemoveProvider({ provider, actions }: { provider: ProviderStatus; actions: ProviderActions }) {
  const tr = useT();
  const remove = () => {
    confirmDialog({
      title: tr("web.providers.remove_confirm", { name: provider.name }),
      message: tr("web.providers.remove_hint", { key: provider.key_env || "-" }), danger: true,
    }).then((ok) => ok ? actions.remove(provider.id) : undefined).catch(() => undefined);
  };
  return <div className="prov-foot">
    <button type="button" className="button sbtn danger" onClick={remove}>
      {tr("web.providers.remove")}
    </button>
  </div>;
}

/**
 * The provider turned the credential down on the last model list. Says where
 * the credential comes from and the shortest way out: remove a bad key when a
 * sign-in can take over, or replace it.
 */
function RefusedNotice({ provider, ctx, checking, onRetry }: {
  provider: ProviderStatus; ctx: SectionContext; checking: boolean; onRetry: () => void;
}) {
  const tr = useT();
  const chatgpt = ctx.runtime.view?.chatgpt;
  const source = ctx.secrets.data?.secrets.find((item) => item.name === provider.key_env)?.source;
  const byKey = provider.credential === "api_key";
  const signInWaits = byKey && provider.sign_in === "chatgpt" && Boolean(chatgpt?.connected && chatgpt.sharing);
  const switchToSignIn = async () => {
    if (!await confirmDialog({ title: tr("web.secret.remove_confirm", { name: provider.key_env }), danger: true })) return;
    if (await ctx.secrets.set(provider.key_env, null)) onRetry();
  };
  let advice: string;
  if (!byKey) advice = tr("web.providers.refused_sign_in_hint");
  else if (source === "env") {
    const after = signInWaits ? ` ${tr("web.providers.refused_then_sign_in")}` : "";
    advice = tr("web.providers.refused_env", { key: provider.key_env }) + after;
  }
  else advice = signInWaits ? tr("web.providers.refused_use_sign_in") : tr("web.providers.refused_replace");
  return <div className="provider-notice" role="alert">
    <Icon name="alert" size={16} />
    <div className="provider-notice-body">
      <p className="provider-notice-title">
        {byKey ? tr("web.providers.refused_key", { name: provider.name, key: provider.key_env }) : tr("web.providers.refused_sign_in", { name: provider.name })}
      </p>
      <p className="hint">{advice}{provider.listed?.error && <span className="provider-notice-detail"> · {provider.listed.error}</span>}</p>
      <div className="provider-notice-actions">
        {signInWaits && source === "file" && <button type="button" className="button primary" onClick={() => { switchToSignIn().catch(() => undefined); }}>
          {tr("web.providers.use_sign_in")}
        </button>}
        <button type="button" className="button" disabled={checking} onClick={onRetry}>
          <Icon name="retry" size={12} />{tr("web.providers.check_again")}
        </button>
      </div>
    </div>
  </div>;
}

const COPY_LABELS = {
  idle: "web.models.chatgpt_copy", copied: "web.copied", failed: "web.models.chatgpt_copy_failed",
};

function ChatGPTLine({ chatgpt, provider, ctx, onSignedIn }: {
  chatgpt: ChatGPTView | undefined; provider: ProviderStatus; ctx: SectionContext; onSignedIn: () => void;
}) {
  const tr = useT();
  const signIn = useChatGPTSignIn(ctx, onSignedIn);
  const link = useCopyFeedback();
  if (chatgpt?.connected) {
    const note = provider.credential === "api_key" ? tr("web.providers.key_wins") : "";
    return <>
      <span className="hint">
        {chatgpt.email ? tr("web.models.chatgpt_connected", { email: chatgpt.email }) : tr("web.models.chatgpt")}
        {!chatgpt.sharing && <> · {tr("web.models.chatgpt_no_sharing")}</>}
        {note && <> · {note}</>}
      </span>
      <span className="secret-control">
        {chatgpt.usage_url && <a className="text-button" href={chatgpt.usage_url} target="_blank" rel="noreferrer">
          {tr("web.models.chatgpt_manage")}<Icon name="share" size={11} />
        </a>}
        <button type="button" className="text-button" onClick={() => {
          confirmDialog({ title: tr("web.models.chatgpt_sign_out_confirm"), danger: true })
            .then((ok) => ok ? signIn.signOut() : undefined).catch(() => undefined);
        }}>{tr("web.models.chatgpt_sign_out")}</button>
      </span>
    </>;
  }
  if (signIn.waiting) {
    return <>
      <span className="hint">{tr("web.models.chatgpt_opening")}</span>
      <a className="text-button" href={signIn.page} target="_blank" rel="noreferrer">{tr("web.models.chatgpt_page")}</a>
      <button type="button" className="text-button" onClick={() => { link.copy(signIn.page).catch(() => undefined); }}>
        {tr(COPY_LABELS[link.status])}</button>
      <button type="button" className="text-button" onClick={signIn.cancel}>{tr("web.cancel")}</button>
    </>;
  }
  return <>
    {signIn.failure
      ? <span className="hint form-error" role="alert">{tr("web.models.chatgpt_failed", { reason: signIn.failure })}</span>
      : <span className="hint">{signIn.timedOut ? tr("web.models.chatgpt_timed_out") : tr("web.models.chatgpt_hint")}</span>}
    <button type="button" className="button" onClick={() => { signIn.start().catch(() => undefined); }}>
      {tr("web.models.chatgpt_continue")}
    </button>
  </>;
}
