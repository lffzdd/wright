import type { ReactNode } from "react";
import { BookOpen, Code, Lightning, Plug, Robot, Terminal } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import type { PluginParts } from "../../../types";
import { counted, PART_KINDS, type PartKind } from "./pluginText";

const TONES = 6;

/**
 * The first letter of a plugin or server, always in the same color for the same name. Lists seldom have pictures, and
 * Wright does not load any from other sites.
 */
export function LetterTile({ name }: { name: string }) {
  const letter = /[\p{L}\p{N}]/u.exec(name)?.[0] ?? "?";
  const tone = [...name.toLowerCase()].reduce((sum, char) => (sum * 31 + (char.codePointAt(0) ?? 0)) % 9973, 7) % TONES;
  return <span className="letter-tile" data-tone={tone} aria-hidden="true">{letter.toUpperCase()}</span>;
}

const ICONS = {
  skills: BookOpen, mcp_servers: Plug, agents: Robot, commands: Terminal, language_servers: Code, hooks: Lightning,
};

export function PartIcon({ kind, size = 13 }: { kind: PartKind; size?: number }) {
  const Shown = ICONS[kind];
  return <Shown size={size} aria-hidden="true" />;
}

/** What a plugin brings, one small label for each kind. */
export function PartTags({ parts }: { parts: PluginParts }) {
  const tr = useT();
  return <>{PART_KINDS.filter((kind) => parts[kind]).map((kind) => <span key={kind} className="listing-tag">
    <PartIcon kind={kind} />{counted(tr, `web.plugins.part.${kind}`, parts[kind] ?? 0)}</span>)}</>;
}

/** A plugin or a server in a list. A click anywhere opens it, apart from the controls in its corner. */
export function ListingCard({ name, badge, by, text, tags, side, off = false, onOpen }: {
  name: string; badge?: ReactNode; by: ReactNode; text: string; tags?: ReactNode; side: ReactNode;
  off?: boolean; onOpen?: () => void;
}) {
  return <li className={`listing-card${off ? " off" : ""}`}>
    <div className="listing-head">
      <LetterTile name={name} />
      <div className="listing-who">
        <div className="listing-title">
          <button type="button" className="listing-name" disabled={!onOpen} onClick={onOpen}>{name}</button>{badge}</div>
        <span className="hint">{by}</span>
      </div>
      <div className="listing-side">{side}</div>
    </div>
    <p className="listing-text">{text}</p>
    <div className="listing-tags">{tags}</div>
  </li>;
}

/** The top of the panel about one plugin or server. */
export function ListingHead({ name, by }: { name: string; by: string }) {
  return <div className="listing-head">
    <LetterTile name={name} />
    <div className="listing-who"><h2>{name}</h2><span className="hint">{by}</span></div>
  </div>;
}
