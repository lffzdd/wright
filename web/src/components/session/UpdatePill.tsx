import { useEffect, useState } from "react";
import { json } from "../../api";
import { useT } from "../../i18n";

const HOURS = 60 * 60 * 1000;

/** Says that there is a newer version; the server looks once a day. */
export function UpdatePill({ enabled, open }: { enabled: boolean; open: () => void }) {
  const tr = useT();
  const [version, setVersion] = useState("");
  useEffect(() => {
    if (!enabled) return undefined;
    let mounted = true;
    const look = () => {
      json<{ version: string }>("/api/v1/settings/release/newer")
        .then((found) => { if (mounted) setVersion(found.version); }).catch(() => undefined);
    };
    look();
    const timer = window.setInterval(look, 6 * HOURS);
    return () => { mounted = false; window.clearInterval(timer); };
  }, [enabled]);
  if (!version) return null;
  return <button type="button" className="button sm update-pill" data-tip={tr("web.settings.release_available", { version })} onClick={open}>
    {tr("web.release.pill")}
  </button>;
}
