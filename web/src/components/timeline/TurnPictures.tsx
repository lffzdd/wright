import { useState } from "react";
import { useT } from "../../i18n";
import { isPicture } from "../code/fileRef";
import { useFileContext, useOpenFile } from "../code/openFile";
import type { TurnFileChange } from "./turnSummary";

/** More than this is a set of assets rather than something to look at. */
const PICTURES_SHOWN = 4;

const outside = (path: string) => /^(?:\/|[A-Za-z]:[\\/])/.test(path);

/** Whether the reply draws the picture itself: `![alt](path)`. */
function drawnIn(reply: string, path: string): boolean {
  const name = path.split("/").pop() ?? path;
  return [...reply.matchAll(/!\[[^\]]*\]\(([^)]*)\)/g)]
    .some(([, target]) => target.includes(name) || target.includes(encodeURIComponent(name)));
}

/** The pictures a turn made or changed, so a chart can be seen without opening its file. */
export function TurnPictures({ files, reply = "" }: { files: TurnFileChange[]; reply?: string }) {
  const tr = useT();
  const openFile = useOpenFile();
  const { pictureUrl } = useFileContext();
  const [missing, setMissing] = useState<string[]>([]);
  if (!pictureUrl) return null;
  const shown = files.filter(({ path, deleted }) => (
    !deleted && isPicture(path) && !outside(path) && !missing.includes(path) && !drawnIn(reply, path)
  )).slice(0, PICTURES_SHOWN);
  if (!shown.length) return null;
  return <div className={`sum-pictures${shown.length === 1 ? " single" : ""}`}>
    {shown.map(({ path }) => <button type="button" key={path} title={path}
      aria-label={tr("web.turn.open_picture", { name: path })} onClick={() => openFile?.(path)}>
      <img src={pictureUrl(path)} alt="" loading="lazy" onError={() => setMissing((paths) => [...paths, path])} />
    </button>)}
  </div>;
}
