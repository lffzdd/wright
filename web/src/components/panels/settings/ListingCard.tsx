import type { PointerEvent, ReactNode } from "react";
import { BookOpen, Code, GithubLogo, GlobeSimple, Lightning, Plug, Robot, Terminal } from "@phosphor-icons/react";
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
export function ListingCard({
  name, badge, by, text, tags, side, tile, off = false, className = "", group, onOpen, onPointerDown,
}: {
  name: string; badge?: ReactNode; by: ReactNode; text: string; tags?: ReactNode; side: ReactNode;
  /** In place of the first letter. */
  tile?: ReactNode;
  off?: boolean; className?: string; group?: string; onOpen?: () => void;
  onPointerDown?: (event: PointerEvent<HTMLLIElement>) => void;
}) {
  return <li className={`listing-card${off ? " off" : ""} ${className}`.trim()} data-group={group} onPointerDown={onPointerDown}>
    <div className="listing-head">
      {tile ?? <LetterTile name={name} />}
      <div className="listing-who">
        <div className="listing-title">
          <button type="button" className="listing-name" disabled={!onOpen} onClick={onOpen}>{name}</button>{badge}</div>
        <span className="hint">{by}</span>
      </div>
      <div className="listing-side" onPointerDown={(event) => event.stopPropagation()}>{side}</div>
    </div>
    <p className="listing-text">{text}</p>
    <div className="listing-tags">{tags}</div>
  </li>;
}

/** Where a link leads, in short: the repository on GitHub, or the site. Null for what is no address. */
function placeOf(address: string) {
  const [, hostname, path = ""] = /^https?:\/\/([^/?#:]+)[^/?#]*([^?#]*)/i.exec(address) ?? [];
  if (!hostname) return null;
  const [owner, name] = path.split("/").filter(Boolean);
  if (hostname.toLowerCase() === "github.com" && name) return { github: true, text: `${owner}/${name.replace(/\.git$/, "")}` };
  return { github: false, text: hostname.replace(/^www\./, "") };
}

/** The code and the website of a plugin or server; one button when both are the same repository. */
export function SourceLinks({ code, website }: { code?: string; website?: string }) {
  const tr = useT();
  const links = ([["code", code], ["homepage", website]] as const).flatMap(([kind, address = ""]) => {
    const place = placeOf(address);
    return place ? [{ kind, address, ...place }] : [];
  });
  const shown = links.filter(({ text }, index) => (
    links.findIndex((link) => link.text.toLowerCase() === text.toLowerCase()) === index));
  if (!shown.length) return null;
  return <div className="source-links">{shown.map(({ kind, address, github, text }) => {
    const label = tr(`web.plugins.${github ? "code" : kind}`);
    return <a key={kind} className="button" href={address} target="_blank" rel="noreferrer" data-tip={label}
      aria-label={`${label}: ${text}`}>
      {github ? <GithubLogo size={16} aria-hidden="true" /> : <GlobeSimple size={16} aria-hidden="true" />}
      <span>{text}</span></a>;
  })}</div>;
}

/** The top of the panel about one plugin or server. */
export function ListingHead({ name, by }: { name: string; by: string }) {
  return <div className="listing-head">
    <LetterTile name={name} />
    <div className="listing-who"><h2>{name}</h2><span className="hint">{by}</span></div>
  </div>;
}
