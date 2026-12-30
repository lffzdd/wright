import { useEffect, useState } from "react";
import { Check } from "@phosphor-icons/react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { snapshotOf } from "../panels/memory/snapshot";
import type { Matter } from "../panels/memory/types";
import { rowTime } from "./session";

const SHOWN = 3;

/** What the user has under way in this project or everywhere, the latest first. */
export function usePickUp(projectId: string | null, off: boolean) {
  const [found, setFound] = useState<{ projectId: string; matters: Matter[] } | null>(null);
  useEffect(() => {
    if (!projectId || off) return undefined;
    let current = true;
    api.memory(projectId).then((raw) => {
      const { matters, spaces } = snapshotOf(raw);
      // A topic's matters belong to the topic, which a new session has not opened.
      const topics = new Set(spaces.filter((space) => space.type === "personal").map((space) => space.id));
      const open = matters.filter((item) => item.status === "open" && !topics.has(item.space_id))
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
      if (current) setFound({ projectId, matters: open });
    }).catch(() => undefined); // The page works without them.
    return () => { current = false; };
  }, [projectId, off]);
  const matters = !off && found?.projectId === projectId ? found?.matters ?? [] : [];
  const finish = async (matter: Matter) => {
    if (!projectId) return;
    await api.updateMatter(projectId, matter.id, { status: "done" });
    setFound((value) => value && { ...value, matters: value.matters.filter((item) => item.id !== matter.id) });
  };
  return { matters: matters.slice(0, SHOWN), finish };
}

/** Things to go on with. Picking one writes the first message, for the user to send. */
export function PickUp({ matters, finish, onPick, onError }: ReturnType<typeof usePickUp> & {
  onPick: (prompt: string) => void;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const done = tr("web.memory.matter.finish");
  return <section className="work-recent pick-up" aria-label={tr("web.pick_up.title")}>
    <header><h2>{tr("web.pick_up.title")}</h2></header>
    <ul>{matters.map((matter) => <li key={matter.id}>
      <button type="button" title={[matter.progress, matter.next_step].filter(Boolean).join("\n")}
        onClick={() => onPick(tr("web.pick_up.prompt", { title: matter.title }))}>
        <b>{matter.title}</b>
        <span>{matter.next_step || matter.progress}</span>
        <time>{rowTime(matter.updated_at)}</time>
      </button>
      <button type="button" className="icon-button" aria-label={`${done}: ${matter.title}`} data-tip={done}
        onClick={() => { finish(matter).catch(onError); }}><Check size={14} /></button>
    </li>)}</ul>
  </section>;
}
