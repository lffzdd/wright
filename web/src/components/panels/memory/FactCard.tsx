import { useState } from "react";
import { DotsThree, FolderSimple, GlobeSimple, PencilSimple, User } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { MenuButton } from "../../ui/Menu";
import { alwaysTaken, confirmFact, factMenu } from "./factActions";
import { FactEditor } from "./FactEditor";
import { plainText, spaceName } from "./labels";
import type { Fact, RunAction, Space } from "./types";

export function SpaceIcon({ spaceId }: { spaceId: string }) {
  if (spaceId === "global") return <GlobeSimple size={12} aria-hidden="true" />;
  if (spaceId.startsWith("repo:")) return <FolderSimple size={12} aria-hidden="true" />;
  return <User size={12} aria-hidden="true" />;
}

/** A fact in the list; its words open the page with everything about it. */
export function FactCard({ projectId, fact, added, spaces, run, onOpen }: {
  projectId: string; fact: Fact;
  /** Found when looking back at a conversation. */
  added: boolean;
  spaces: Space[]; run: RunAction; onOpen: () => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  const inferred = fact.origin === "agent_inferred";
  const always = alwaysTaken(fact);
  if (editing) {
    return <li className="mem-item open"><FactEditor projectId={projectId} fact={fact} run={run} onClose={() => setEditing(false)} /></li>;
  }
  return <li className="mem-item">
    <div className="mem-item-head">
      <button type="button" className="mem-item-body" onClick={onOpen}>
        <p className="mem-item-text">{plainText(fact.content)}</p>
        <div className="mem-item-meta">
          <span className="mem-meta-item"><SpaceIcon spaceId={fact.space_id} />{spaceName(tr, fact.space_id, spaces)}</span>
          <span>{tr(inferred && added ? "web.memory.fact.added_later" : `web.memory.origin.${fact.origin}`)}</span>
          {always !== (fact.kind === "rule") && <span className="mem-use">{tr(`web.memory.use.${always ? "always" : "relevant"}`)}</span>}
        </div>
      </button>
      <div className="mem-item-actions">
        {inferred && <button type="button" className="button mem-confirm" data-tip={tr("web.memory.fact.confirm_hint")}
          onClick={() => confirmFact(projectId, fact, run)}>{tr("web.memory.fact.confirm")}</button>}
        <button type="button" className="icon-button" aria-label={tr("web.panel.edit")} data-tip={tr("web.panel.edit")}
          onClick={() => setEditing(true)}><PencilSimple size={14} /></button>
        <MenuButton label={tr("web.panel.actions_for", { name: fact.content.slice(0, 40) })} items={factMenu(tr, projectId, fact, run)}>
          <DotsThree size={16} weight="bold" />
        </MenuButton>
      </div>
    </div>
  </li>;
}
