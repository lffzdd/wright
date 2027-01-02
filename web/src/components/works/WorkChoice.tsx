import { CaretDown } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import type { Mix } from "../../app/useMixes";
import { useT } from "../../i18n";
import type { RuntimeSettingsView, Work } from "../../types";
import { useBlocks, weighsOnBlocks } from "../panels/settings/blocks/useBlocks";
import { SessionBoard, type BoardActions } from "./SessionBoard";
import { brickOf } from "./workBricks";
import { WorkIcon } from "./WorkIcon";

export type WorkChoices = BoardActions & {
  /** What was changed for the next conversation. */
  mix: Mix | null;
};

/** What a new conversation starts with. It opens the board below the message box, and closes it again. */
export function WorkChoice({ work, mix, open, onToggle }: {
  work: Work; mix: Mix | null; open: boolean; onToggle: () => void;
}) {
  const tr = useT();
  const changes = mix ? mix.added.length + mix.removed.length : 0;
  return <button type="button" className="env-pill" aria-expanded={open} aria-label={tr("web.work.choose")}
    data-tip={open ? undefined : tr("web.board.open_tip")} onClick={onToggle}>
    <WorkIcon work={work} /><span className="env-pill-text">
      {work.name}{changes > 0 && ` · ${tr("web.board.changed", { count: changes })}`}</span>
    <CaretDown size={10} weight="bold" />
  </button>;
}

const unused = async () => undefined;

/** The board of the next conversation, below its message box. */
export function NewSessionBoard({ work, mix, projectId, model, settings, ...actions }: WorkChoices & {
  work: Work; projectId: string | null; model: string; settings?: RuntimeSettingsView | null;
}) {
  const { view, reload } = useBlocks(projectId, unused, () => undefined, model);
  // What a block needs may have been set up meanwhile.
  const weighs = weighsOnBlocks(settings ?? null);
  const before = useRef(weighs);
  useEffect(() => {
    if (before.current !== weighs) void reload();
    before.current = weighs;
  }, [weighs, reload]);
  const base = [...work.blocks ?? view?.on ?? [], ...work.works.map(brickOf)];
  return <SessionBoard {...actions} work={work} view={view} base={base} blocks={mix?.blocks ?? base}
    onSave={actions.onSave && (async (name, like, blocks) => {
      const made = await actions.onSave?.(name, like, blocks) ?? null;
      if (made) actions.onPick(made);
      return made;
    })} />;
}
