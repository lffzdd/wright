import { CodeBlock } from "./CodeBlock";
import { DiagramBlock } from "./DiagramBlock";
import { Formula } from "./Formula";

/** A block between fences, as what its language says it is. `closed` is false while the end has not come yet. */
export function FencedBlock({ code, lang, closed = true }: { code: string; lang?: string; closed?: boolean }) {
  const name = lang?.trim().split(/\s+/)[0].toLowerCase();
  if (name === "mermaid") return <DiagramBlock code={code} ready={closed} />;
  if (name === "math" && closed) return <Formula tex={code} display />;
  return <CodeBlock code={code} lang={lang} />;
}
