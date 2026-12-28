import type { CSSProperties, HTMLAttributes, Ref } from "react";
import { LockSimple } from "@phosphor-icons/react";
import { shortTokens } from "../../../../blocks";
import { useT } from "../../../../i18n";
import { useBrickWords } from "../../../works/workBricks";
import { BlockIcon } from "./BlockIcon";

type BrickProps = {
  id: string; group: string; tokens: number; locked?: boolean; lit?: boolean; className?: string;
  /** What the longest edge stands for. */
  most: number;
  ref?: Ref<HTMLButtonElement>;
} & Omit<HTMLAttributes<HTMLButtonElement>, "id">;

/** All bricks are of one size; the edge along the bottom is as long as what the brick costs. */
export function Brick({ id, group, tokens, most, locked = false, lit = false, className = "", ref, ...rest }: BrickProps) {
  const tr = useT();
  const { name } = useBrickWords()(id);
  const share = { "--share": tokens / Math.max(most, 1) } as CSSProperties;
  return <button ref={ref} type="button" className={`brick${locked ? " locked" : ""}${lit ? " lit" : ""} ${className}`.trim()}
    data-group={group} data-brick={id} style={share}
    data-tip={`${name} · ${tr("web.blocks.tokens", { count: tokens.toLocaleString() })}`}
    aria-label={tr(locked ? "web.blocks.brick_locked" : "web.blocks.brick", { name })} {...rest}>
    <BlockIcon id={id} />
    <span className="brick-name">{name}</span>
    {locked && <LockSimple size={12} aria-hidden="true" />}
    {tokens > 0 && <span className="brick-cost">{shortTokens(tokens)}</span>}
    {tokens > 0 && <span className="brick-edge" aria-hidden="true" />}
  </button>;
}
