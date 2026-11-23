import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Grants } from "../../types";
import { InlineSelect } from "../ui/InlineSelect";
import { useGrantMutate } from "./useGrantMutate";

export function PermissionGrantManualAdd({ sessionId, grants, update }: {
  sessionId: string;
  grants: Grants;
  update: (value: Grants) => void;
}) {
  const tr = useT();
  const [path, setPath] = useState("");
  const [kind, setKind] = useState("file");
  const [write, setWrite] = useState(false);
  const [lifetime, setLifetime] = useState("project");
  const { mutate, busy, error, notice } = useGrantMutate(sessionId, update);
  return <div className="grant-add-section" aria-label={tr("web.add_rule")}>
    <details className="grant-add-card">
      <summary className="grant-add-summary">
        <span className="grant-add-summary-copy">
          <span className="grant-add-title">{tr("web.add_rule")}</span>
          <span className="grant-add-hint">{tr("web.add_rule_hint")}</span>
        </span>
      </summary>
      <div className="grant-add-body">
        {error && <p className="form-error" role="alert">{error}</p>}
        {notice && <p className="hint" role="status">{notice}</p>}
        <form className="grant-form" onSubmit={(event) => {
          event.preventDefault();
          const grantPayload = { kind, path: path.trim(), operations: write ? ["file_read", "file_write"] : ["file_read"] };
          void mutate(() => api.addGrant(sessionId, grantPayload, lifetime, grants.version), "web.grant_added")
            .then((ok) => { if (ok) setPath(""); });
        }}>
          <InlineSelect label={tr("web.scope_label")} value={kind} onChange={setKind} options={[
            { value: "file", label: tr("web.grant_kind.file") },
            { value: "directory", label: tr("web.grant_kind.directory") },
          ]} />
          <label>{tr("web.path")}<input className="grant-path-input" required value={path}
            onChange={(event) => setPath(event.target.value)} placeholder={tr("web.path")}
            aria-label={tr("web.path")} /></label>
          <div className="grant-form-row">
            <InlineSelect label={tr("web.operations")} value={write ? "write" : "read"}
              onChange={(next) => setWrite(next === "write")} options={[
                { value: "read", label: tr("web.read_only") },
                { value: "write", label: tr("web.read_write") },
              ]} />
            <InlineSelect label={tr("web.lifetime")} value={lifetime} onChange={setLifetime} options={[
              { value: "project", label: tr("web.lifetime.project") },
              { value: "session", label: tr("web.lifetime.session") },
              { value: "user", label: tr("web.lifetime.user") },
            ]} />
          </div>
          <div className="grant-form-foot">
            <button className="button primary grant-form-submit" disabled={busy || !path.trim()}>
              {tr(busy ? "web.submitting" : "web.add_grant")}
            </button>
          </div>
          {lifetime === "user" && <p className="hint">{tr("web.cross_project")}</p>}
          {path.trim() ? <p className="grant-summary" aria-live="polite">
            {path} · {tr(`web.grant_kind.${kind}`)} · {tr(write ? "web.read_write" : "web.read_only")} · {tr(`web.lifetime.${lifetime}`)}
          </p> : null}
        </form>
      </div>
    </details>
  </div>;
}
