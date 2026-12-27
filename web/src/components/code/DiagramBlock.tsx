import { ArrowsOut, Code, TreeStructure } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import { ImageLightbox } from "../ui/ImageLightbox";
import { CodeBlock } from "./CodeBlock";
import { useDiagram } from "./diagram";

/** A Mermaid diagram drawn in place of its text, which stays one click away. `ready` once all of it is written. */
export function DiagramBlock({ code, ready }: { code: string; ready: boolean }) {
  const tr = useT();
  const { picture, failed } = useDiagram(code, ready);
  const [asText, setAsText] = useState(false);
  const [large, setLarge] = useState(false);
  if (!picture) return <CodeBlock code={code} lang="mermaid" note={failed ? tr("web.diagram.failed") : undefined} />;

  const switchLabel = tr(asText ? "web.diagram.show" : "web.diagram.source");
  const name = tr("web.diagram.name");
  const actions = <>
    <button type="button" className="icon-button" aria-label={switchLabel} data-tip={switchLabel}
      onClick={() => setAsText(!asText)}>
      {asText ? <TreeStructure size={13} aria-hidden="true" /> : <Code size={13} aria-hidden="true" />}
    </button>
    {!asText && <button type="button" className="icon-button" aria-label={tr("web.diagram.enlarge")}
      data-tip={tr("web.diagram.enlarge")} onClick={() => setLarge(true)}><ArrowsOut size={13} aria-hidden="true" /></button>}
  </>;
  return <>
    <CodeBlock code={code} lang="mermaid" actions={actions}
      picture={asText ? undefined : <div className="diagram">
        <img src={picture.src} width={picture.width} height={picture.height} alt={name} />
      </div>} />
    {large && <ImageLightbox images={[{ src: picture.large, filename: name, saveAs: `${tr("web.diagram.file")}.svg` }]} index={0}
      onIndex={() => undefined} onClose={() => setLarge(false)} />}
  </>;
}
