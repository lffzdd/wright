import { Warning } from "@phosphor-icons/react";
import { createElement, useEffect, useState, type ComponentType } from "react";
import { useT } from "../../i18n";

/** Shown when a part of the page could not be fetched, e.g. after Wright was updated under an open tab. */
function PartMissing() {
  const tr = useT();
  return <div className="toast" role="alert">
    <Warning size={16} />
    <span>{tr("web.part_missing")}</span>
    <button className="icon-button" onClick={() => location.reload()}>{tr("web.reload")}</button>
  </div>;
}

/**
 * A component whose code is fetched when it is first shown, or earlier through `preload`.
 *
 * Unlike `React.lazy`, a preloaded part renders in the same commit, so nothing
 * flickers, and a failed fetch shows a message instead of taking the page down.
 */
export function onDemand<P extends object>(load: () => Promise<ComponentType<P>>) {
  let ready: ComponentType<P> | null = null;
  let loading: Promise<void> | null = null;
  const preload = () => {
    loading ??= load().then(
      (component) => { ready = component; },
      (error) => { loading = null; throw error; },
    );
    return loading;
  };
  function OnDemand(props: P) {
    const [outcome, setOutcome] = useState<"loading" | "ready" | "failed">("loading");
    useEffect(() => {
      if (ready) return;
      let live = true;
      preload().then(() => "ready" as const, () => "failed" as const).then((result) => { if (live) setOutcome(result); });
      return () => { live = false; };
    }, []);
    if (ready) return createElement(ready, props);
    return outcome === "failed" ? <PartMissing /> : null;
  }
  return Object.assign(OnDemand, { preload });
}
