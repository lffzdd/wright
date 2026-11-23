import { Icon } from "../../ui/Icon";
import { useState, type CSSProperties, type FormEvent, type ReactNode } from "react";
import { useT } from "../../../i18n";
import type { ChatGPTView, ProviderStatus } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { MenuButton, type MenuEntry } from "../../ui/Menu";
import { Tag } from "../capability";
import { relativeTime } from "../memory/labels";
import type { SectionContext } from "./entries";
import { ProviderAddForm } from "./ProviderAddForm";
import { providerBrand } from "./providerBrand";
import { useChatGPTSignIn, useProviderActions, type ProviderActions } from "./providers";
import { SecretControl } from "./SecretField";

type Tr = ReturnType<typeof useT>;

const STATE_TONE = {
  ready: "ok", key_refused: "danger", needs_key: "neutral", needs_base_url: "warning", disabled: "neutral",
} as const;

/** Not set up yet, so one line each below the providers in use. A provider with a sign-in keeps its card. */
function idle(provider: ProviderStatus): boolean {
  if (provider.sign_in) return false;
  return provider.status === "needs_key" || provider.status === "disabled"
    || (provider.status === "needs_base_url" && !provider.key_set);
}

/** Providers in use with their key, endpoint, sign-in and models; the rest one line each; then a form to add one. */
export function ProvidersCard({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const actions = useProviderActions(ctx);
  const [adding, setAdding] = useState(false);
  const overview = ctx.runtime.view?.models;
  if (!overview) return null;
  const active = overview.providers.filter((provider) => !idle(provider));
  const rest = overview.providers.filter(idle);
  return <div className="providers-card">
    {overview.config.error && <p className="settings-problem settings-gated" role="alert">
      {tr("web.providers.config_error", { error: overview.config.error })}
    </p>}
    {active.length > 0 && <ul className="provider-list">
      {active.map((provider) => <ProviderItem key={provider.id} provider={provider} ctx={ctx} actions={actions} />)}
    </ul>}
    {rest.length > 0 && <section className="provider-idle" aria-label={tr("web.providers.idle_title")}>
      <p className="provider-idle-title">{tr("web.providers.idle_title")}<span className="hint">{tr("web.providers.idle_hint")}</span></p>
      <ul className="provider-list">
        {rest.map((provider) => <IdleProvider key={provider.id} provider={provider} ctx={ctx} actions={actions} />)}
      </ul>
    </section>}
    {adding
      ? <ProviderAddForm templates={overview.templates} onCancel={() => setAdding(false)}
        onAdd={async (form) => {
          const added = await actions.add(form);
          if (added) setAdding(false);
        }} />
      : <div className="settings-card-foot">
        <button type="button" className="text-button entry-add" onClick={() => setAdding(true)}>
          <Icon name="plus" size={12} />{tr("web.providers.add")}
        </button>
        <span className="hint">{tr("web.providers.foot_hint")}</span>
      </div>}
  </div>;
}

function ProviderItem({ provider, ctx, actions }: {
  provider: ProviderStatus; ctx: SectionContext; actions: ProviderActions;
}) {
  const tr = useT();
  const [editingEndpoint, setEditingEndpoint] = useState(provider.needs_base_url && !provider.base_url);
  const refresh = () => { actions.refresh(provider.id).catch(() => undefined); };
  const head = <div className="provider-head">
    <ProviderMark provider={provider} large />
    <span className="provider-name">{provider.name}</span>
    <Tag tone={STATE_TONE[provider.status]}>{tr(`web.providers.status.${provider.status}`)}</Tag>
    {!provider.builtin && <Tag>{tr(`web.providers.protocol.${provider.protocol}`)}</Tag>}
    <div className="provider-menu">
      <MenuButton label={tr("web.panel.actions_for", { name: provider.name })}
        items={menuItems(tr, provider, actions, () => setEditingEndpoint(true))}>
        <Icon name="dots" size={16} />
      </MenuButton>
    </div>
  </div>;
  if (!provider.enabled) return <li className="provider off">{head}</li>;
  return <li className={`provider${provider.status === "key_refused" ? " refused" : ""}`}>
    {head}
    {editingEndpoint
      ? <EndpointEditor provider={provider} onDone={() => setEditingEndpoint(false)} actions={actions}
        focus={Boolean(provider.base_url)} />
      : provider.base_url && <code className="provider-endpoint">{provider.base_url}</code>}
    {provider.status === "key_refused" && <RefusedNotice provider={provider} ctx={ctx} onRetry={refresh} />}
    {provider.key_env
      ? <div className="provider-line">
        <code className="runtime-key">{provider.key_env}</code>
        <SecretControl name={provider.key_env} secrets={ctx.secrets} onChanged={refresh} />
      </div>
      : <p className="hint provider-line">{tr("web.providers.no_key_needed")}</p>}
    {provider.sign_in === "chatgpt"
      && <ChatGPTLine chatgpt={ctx.runtime.view?.chatgpt} provider={provider} ctx={ctx} onSignedIn={refresh} />}
    <ModelsLine provider={provider} onRefresh={refresh} />
  </li>;
}

/** One line: name, why it is not in use, and the one step that connects it. */
function IdleProvider({ provider, ctx, actions }: {
  provider: ProviderStatus; ctx: SectionContext; actions: ProviderActions;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  if (open) return <ProviderItem provider={provider} ctx={ctx} actions={actions} />;
  const refresh = () => { actions.refresh(provider.id).catch(() => undefined); };
  let step: ReactNode = null;
  if (provider.status === "needs_base_url") {
    step = <button type="button" className="button" onClick={() => setOpen(true)}>{tr("web.providers.set_up")}</button>;
  } else if (provider.status === "needs_key") {
    step = <SecretControl name={provider.key_env} secrets={ctx.secrets} onChanged={refresh} />;
  }
  return <li className={`provider-row${provider.enabled ? "" : " off"}`}>
    <ProviderMark provider={provider} />
    <span className="provider-name">{provider.name}</span>
    {provider.status !== "needs_key" && <Tag tone={STATE_TONE[provider.status]}>{tr(`web.providers.status.${provider.status}`)}</Tag>}
    {provider.key_env && <code className="runtime-key">{provider.key_env}</code>}
    <span className="provider-row-step">{step}</span>
    <MenuButton label={tr("web.panel.actions_for", { name: provider.name })}
      items={menuItems(tr, provider, actions, () => setOpen(true))}>
      <Icon name="dots" size={16} />
    </MenuButton>
  </li>;
}

function ProviderMark({ provider, large = false }: { provider: ProviderStatus; large?: boolean }) {
  const { mark, color } = providerBrand(provider.id, provider.name);
  return <span aria-hidden="true" className={`pmark${large ? " lg" : ""}`}
    style={{ "--pc": color } as CSSProperties}>{mark}</span>;
}

/**
 * The provider turned the credential down on the last model list. Says where
 * the credential comes from and the shortest way out: remove a bad key when a
 * sign-in can take over, or replace it.
 */
function RefusedNotice({ provider, ctx, onRetry }: {
  provider: ProviderStatus; ctx: SectionContext; onRetry: () => void;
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
        <button type="button" className="button" onClick={onRetry}>
          <Icon name="retry" size={12} />{tr("web.providers.check_again")}
        </button>
      </div>
    </div>
  </div>;
}

function menuItems(tr: Tr, provider: ProviderStatus, actions: ProviderActions, editEndpoint: () => void): MenuEntry[] {
  const items: MenuEntry[] = [];
  if (provider.enabled && (!provider.builtin || provider.needs_base_url)) {
    items.push({ label: tr("web.providers.edit_endpoint"), onSelect: editEndpoint });
  }
  if (provider.enabled && (provider.status === "ready" || provider.status === "key_refused")) {
    items.push({ label: tr("web.providers.refresh"), onSelect: () => { actions.refresh(provider.id).catch(() => undefined); } });
  }
  items.push({
    label: tr(provider.enabled ? "web.providers.turn_off" : "web.providers.turn_on"),
    onSelect: () => { actions.update(provider.id, { enabled: !provider.enabled }).catch(() => undefined); },
  });
  if (!provider.builtin) {
    items.push({
      label: tr("web.providers.remove"), danger: true,
      onSelect: () => {
        confirmDialog({
          title: tr("web.providers.remove_confirm", { name: provider.name }),
          message: tr("web.providers.remove_hint", { key: provider.key_env || "-" }), danger: true,
        }).then((ok) => ok ? actions.remove(provider.id) : undefined).catch(() => undefined);
      },
    });
  }
  return items;
}

/** Focuses itself only when opened on purpose, not when shown because the endpoint is missing. */
function EndpointEditor({ provider, actions, onDone, focus }: {
  provider: ProviderStatus; actions: ProviderActions; onDone: () => void; focus: boolean;
}) {
  const tr = useT();
  const [value, setValue] = useState(provider.base_url ?? "");
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (await actions.update(provider.id, { base_url: value.trim() })) onDone();
  };
  return <form className="provider-endpoint-form" onSubmit={(event) => { submit(event).catch(() => undefined); }}>
    <input className="mono-input" value={value} spellCheck={false} placeholder="https://…/v1" autoFocus={focus}
      aria-label={tr("web.providers.endpoint_for", { name: provider.name })} onChange={(event) => setValue(event.target.value)} />
    <button type="submit" className="button primary" disabled={!value.trim()}>{tr("web.providers.save")}</button>
    {provider.base_url && <button type="button" className="text-button" onClick={onDone}>{tr("web.cancel")}</button>}
  </form>;
}

function ModelsLine({ provider, onRefresh }: { provider: ProviderStatus; onRefresh: () => void }) {
  const tr = useT();
  const listed = provider.listed;
  const error = provider.status === "key_refused" ? null : listed?.error;
  let text = tr("web.providers.models_never");
  if (listed) {
    const when = relativeTime(tr, new Date(listed.fetched_at * 1000).toISOString());
    text = tr("web.providers.models_count", { count: listed.count, when });
  }
  return <div className="provider-models">
    <span className="hint">{text}</span>
    {error && <span className="settings-problem">{error}</span>}
    {provider.status === "ready" && <button type="button" className="text-button" onClick={onRefresh}>
      <Icon name="retry" size={12} />{tr("web.providers.refresh")}
    </button>}
  </div>;
}

function ChatGPTLine({ chatgpt, provider, ctx, onSignedIn }: {
  chatgpt: ChatGPTView | undefined; provider: ProviderStatus; ctx: SectionContext; onSignedIn: () => void;
}) {
  const tr = useT();
  const signIn = useChatGPTSignIn(ctx, onSignedIn);
  if (chatgpt?.connected) {
    const note = provider.credential === "api_key" ? tr("web.providers.key_wins") : "";
    return <div className="provider-line">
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
    </div>;
  }
  if (signIn.waiting) {
    return <div className="provider-line">
      <span className="hint">{tr("web.models.chatgpt_opening")}</span>
      <button type="button" className="text-button" onClick={signIn.cancel}>{tr("web.cancel")}</button>
    </div>;
  }
  return <div className="provider-line">
    <span className="hint">{signIn.timedOut ? tr("web.models.chatgpt_timed_out") : tr("web.models.chatgpt_hint")}</span>
    <button type="button" className="button" onClick={() => { signIn.start().catch(() => undefined); }}>
      {tr("web.models.chatgpt_continue")}
    </button>
  </div>;
}
