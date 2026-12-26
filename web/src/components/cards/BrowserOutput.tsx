import { ArrowSquareOut, WarningCircle } from "@phosphor-icons/react";
import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { ArtifactRef } from "../../types";
import { Expandable } from "./StructuredOutput";
import { httpUrl, PlainOutput } from "./ToolBodies";

const strings = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);

export const isBrowserTool = (name: string): boolean => name.startsWith("browser_");

/** What a browser call was about, for the card's head: the address, or the action and its target. */
export function browserSubject(name: string, args?: Record<string, unknown>): string {
  const { action, ref, text, width, height } = args ?? {};
  const size = width || height ? `${String(width ?? "")}×${String(height ?? "")}` : "";
  // The size tells a look at the phone layout from one at the desktop.
  if (name === "browser_open") return [args?.url, size].filter(Boolean).map(String).join(" · ");
  if (name === "browser_eval") return String(args?.script ?? "");
  if (name === "browser_read") return String(args?.what ?? "page");
  return [action, ref, text, size].filter(Boolean).map(String).join(" ");
}

/** The images a tool returned; each opens in full size in a new tab. */
export function ToolImages({ images, sessionId }: { images: ArtifactRef[]; sessionId: string }) {
  const tr = useT();
  const [missing, setMissing] = useState<string[]>([]);
  return <div className="tool-images">
    {images.map((image) => missing.includes(image.id)
      ? <p key={image.id} className="empty-small">{tr("web.tool.image_missing", { name: image.name })}</p>
      : <a key={image.id} href={api.artifactUrl(sessionId, image.id)} target="_blank" rel="noopener noreferrer"
          title={tr("web.tool.image_open")}>
          <img src={api.artifactUrl(sessionId, image.id)} alt={image.name} loading="lazy"
            onError={() => setMissing((ids) => [...ids, image.id])} />
        </a>)}
  </div>;
}

function Lines({ title, lines }: { title: string; lines: string[] }) {
  return <div className="browser-lines">
    <div className="browser-lines-title"><WarningCircle size={13} weight="fill" aria-hidden="true" />{title}</div>
    <ul>{lines.map((line, index) => <li key={index}>{line}</li>)}</ul>
  </div>;
}

/** A page the agent looked at: where it was, what went wrong in it, and its text. */
export function BrowserOutput({ data }: { data: Record<string, unknown> }) {
  const tr = useT();
  const url = typeof data.url === "string" ? data.url : "";
  const href = httpUrl(url);
  const problems = strings(data.problems);
  const blocked = strings(data.blocked);
  const lines = strings(data.lines);
  const text = [data.page, data.value].find((value) => typeof value === "string") as string | undefined;
  const about = [data.title, data.size].filter((value) => typeof value === "string" && value).join(" · ");
  return <div className="browser-output">
    {url && <div className="browser-where">
      {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="mono">{url}<ArrowSquareOut size={12} aria-hidden="true" /></a>
        : <span className="mono">{url}</span>}
      {about && <span className="browser-about">{about}</span>}
    </div>}
    {problems.length > 0 && <Lines title={tr("web.browser.problems")} lines={problems} />}
    {blocked.length > 0 && <Lines title={tr("web.browser.blocked")} lines={blocked} />}
    {Array.isArray(data.lines) && !lines.length && <p className="empty-small">{tr("web.browser.nothing_logged")}</p>}
    {lines.length > 0 && <PlainOutput body={lines.join("\n")} failed={false} structured={false} live={false} />}
    {text && <Expandable><pre className="term-body">{text}</pre></Expandable>}
  </div>;
}

/** Where a server the command started answers, and whether others in the network reach it. */
export function ServedPorts({ data }: { data?: Record<string, unknown> | null }) {
  const tr = useT();
  const serving = strings(data?.serving).filter(httpUrl);
  const exposed = strings(data?.open_to_network);
  if (!serving.length) return null;
  return <div className="served-ports">
    {serving.map((url) => <a key={url} href={url} target="_blank" rel="noopener noreferrer" className="mono">
      {url}<ArrowSquareOut size={12} aria-hidden="true" /></a>)}
    {exposed.length > 0 && <span className="served-exposed" role="status">
      <WarningCircle size={13} weight="fill" aria-hidden="true" />{tr("web.browser.open_to_network", { ports: exposed.join(", ") })}
    </span>}
  </div>;
}
