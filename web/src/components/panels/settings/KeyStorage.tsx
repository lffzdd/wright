import { useState } from "react";
import { useT } from "../../../i18n";
import { present, type Entry, type SectionContext } from "./entries";

const KEY = "keys.storage";

/** Where saved keys are kept, with a way to take along the ones saved before. */
export function keyStorageEntries(ctx: SectionContext): Entry[] {
  // Without a keychain there is nothing to choose.
  if (!ctx.secrets.data?.keychain) return [];
  return present([ctx.row(KEY, { children: <MoveKeys ctx={ctx} /> }, "keys")]);
}

function MoveKeys({ ctx }: { ctx: SectionContext }) {
  const tr = useT();
  const [moving, setMoving] = useState(false);
  const { secrets } = ctx;
  const view = secrets.data;
  if (!view) return null;
  const to = ctx.runtime.item(KEY)?.value === "file" ? "file" : "keychain";
  const elsewhere = view.secrets.filter((item) => item.source === (to === "file" ? "keychain" : "file"));
  const failed = Object.entries(view.failed ?? {}).filter(([name]) => elsewhere.some((item) => item.name === name));
  if (!elsewhere.length) return null;
  const move = () => {
    setMoving(true);
    void secrets.move(to).finally(() => setMoving(false));
  };
  return <div className="key-move">
    <span>{tr(`web.keys.left_in_${to === "file" ? "keychain" : "file"}`, { count: elsewhere.length })}</span>
    <button type="button" className="button sbtn" disabled={moving} onClick={move}>
      {tr(`web.keys.move_to_${to}`)}
    </button>
    {failed.length > 0 && <p className="settings-problem" role="alert">
      {tr("web.keys.move_failed", { names: failed.map(([name]) => name).join(", "), reason: failed[0][1] })}
    </p>}
  </div>;
}
