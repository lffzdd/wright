import type { CSSProperties, HTMLAttributes, Ref } from "react";
import { LockSimple } from "@phosphor-icons/react";
import { studs } from "../../../../blocks";
import { useT } from "../../../../i18n";
import { BlockIcon } from "./BlockIcon";

/** How wide a brick is follows from what it costs. */
export function brickSize(tokens: number): CSSProperties {
  return { "--studs": studs(tokens) } as CSSProperties;
}

type BrickProps = {
  id: string; group: string; tokens: number; locked?: boolean; className?: string;
  ref?: Ref<HTMLButtonElement>;
} & Omit<HTMLAttributes<HTMLButtonElement>, "id">;

export function Brick({ id, group, tokens, locked = false, className = "", ref, ...rest }: BrickProps) {
  const tr = useT();
  const name = tr(`web.block.${id}`);
  return <button ref={ref} type="button" className={`brick${locked ? " locked" : ""} ${className}`.trim()} data-group={group}
    data-brick={id} style={brickSize(tokens)} data-tip={`${name} · ${tr("web.blocks.tokens", { count: tokens.toLocaleString() })}`}
    aria-label={tr(locked ? "web.blocks.brick_locked" : "web.blocks.brick", { name })} {...rest}>
    <span className="brick-studs" aria-hidden="true">{Array.from({ length: studs(tokens) }, (_, index) => <i key={index} />)}</span>
    <BlockIcon id={id} />
    <span className="brick-name">{name}</span>
    {locked && <LockSimple size={12} aria-hidden="true" />}
  </button>;
}
