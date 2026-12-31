import { useContext, useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { messageOf } from "../panels/settings/resources";
import { WorkBricksContext, type Pick } from "./workBricks";
import { Tag } from "../ui/Tag";

type Item = { id: string; name: string; about: string };

/** What is on in the settings. What is off there is for no work to have. */
const LOOK: Record<"servers" | "skills", (projectId: string | null) => Promise<Item[]>> = {
  servers: async (projectId) => {
    const [{ servers }, { plugins }] = await Promise.all([api.mcpConfig(projectId), api.plugins()]);
    const own = servers.filter((server) => server.enabled && !server.shadowed)
      .map(({ name, url, command }): Item => ({ id: name, name, about: url || command }));
    const brought = plugins.filter((plugin) => plugin.enabled)
      .flatMap((plugin) => plugin.mcp_servers.map((name): Item => ({ id: name, name, about: plugin.name })));
    return [...own, ...brought.filter(({ id }) => !own.some((server) => server.id === id))];
  },
  skills: async (projectId) => (await api.skillSwitches(projectId)).skills.filter(({ enabled }) => enabled)
    .map(({ id, name, description }) => ({ id, name: name || id, about: description })),
};

/** Which MCP servers or skills a work has. None picked is all of them, also those added later. */
export function WorkPicks({ kind }: { kind: "servers" | "skills" }) {
  const choices = useContext(WorkBricksContext)?.choices;
  return choices ? <Picks key={kind} kind={kind} projectId={choices.projectId} {...choices[kind]} /> : null;
}

function Picks({ kind, projectId, chosen, choose }: Pick & { kind: "servers" | "skills"; projectId: string | null }) {
  const tr = useT();
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    LOOK[kind](projectId).then((found) => { if (current) setItems(found); },
      (reason) => { if (current) setError(messageOf(reason)); });
    return () => { current = false; };
  }, [kind, projectId]);
  if (!items) return error ? <p className="settings-problem" role="alert">{error}</p> : null;
  const missing = chosen.filter((id) => !items.some((item) => item.id === id));
  const toggle = (id: string, on: boolean) => choose(on ? [...chosen, id] : chosen.filter((item) => item !== id));
  return <section className="work-sources">
    <header><h3>{tr(`web.work.pick.${kind}`)}</h3></header>
    {items.length + missing.length > 0 ? <label>
      <input type="checkbox" checked={!chosen.length} disabled={!chosen.length} onChange={() => choose([])} />
      <span>{tr("web.work.pick.all")}</span>
    </label> : <p className="hint">{tr(`web.work.pick.${kind}_none`)}</p>}
    <fieldset aria-label={tr(`web.work.pick.${kind}`)}>
      {items.map(({ id, name, about }) => <label key={id} title={about}>
        <input type="checkbox" checked={chosen.includes(id)} onChange={(event) => toggle(id, event.target.checked)} />
        <span>{name}</span></label>)}
      {missing.map((id) => <label key={id}>
        <input type="checkbox" checked onChange={() => toggle(id, false)} />
        <span>{id}</span><Tag>{tr("web.work.pick.missing")}</Tag></label>)}
    </fieldset>
  </section>;
}
