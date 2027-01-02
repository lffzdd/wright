import { toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { useBrickWords } from "../../../works/workBricks";
import { BlockIcon } from "./BlockIcon";
import { InstructionFiles } from "./InstructionFiles";
import { PromptRow } from "./PromptRow";
import { ToolRow } from "./ToolRow";

const find = (view: BlocksView, id: string) => view.blocks.find((item) => item.id === id);

/** Which block a drawer is about, and what it adds to every request. */
export function BlockHead({ id, view }: { id: string; view: BlocksView }) {
  const tr = useT();
  const block = find(view, id);
  const { tokens, tools } = block ?? view.basic;
  const off = toolsOff(tools);
  const cost = tr("web.blocks.tokens", { count: tokens.toLocaleString() });
  return <div className="listing-head block-head" data-group={block?.group ?? "basic"}>
    <span className="block-tile"><BlockIcon id={id} size={18} /></span>
    <div className="listing-who"><h2>{useBrickWords()(id).name}</h2>
      <span className="hint">{cost}{off > 0 && ` · ${tr("web.blocks.tools_off", { count: off })}`}</span></div>
  </div>;
}

/** Its tools and what it says in the prompt, with the cost of each. */
export function BlockInside({ id, view, projectId, model }: {
  id: string; view: BlocksView; projectId: string | null; model?: string;
}) {
  const tr = useT();
  const block = find(view, id);
  const { prompt_tokens, tools } = block ?? view.basic;
  return <><h3 className="block-inside">{tr("web.blocks.inside")}</h3>
    <ul className="tool-rows">
      {tools.map((tool) => <ToolRow key={tool.name} tool={tool} blocks={{ view, projectId }} />)}
      {block?.files ? <InstructionFiles files={block.files} />
        : prompt_tokens > 0 && <PromptRow id={block ? id : "basic"} tokens={prompt_tokens}
          projectId={projectId} model={model} />}
    </ul></>;
}
