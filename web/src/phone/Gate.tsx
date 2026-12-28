import { DeviceMobile, WifiSlash } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../i18n";
import { readInvitation } from "./address";
import type { LinkState } from "./link";

/** In place of the conversations while there is no way to the computer. */
export function Gate({ state, retry }: { state: LinkState | "unsupported"; retry: () => void }) {
  const tr = useT();
  if (state === "connecting" || state === "connected") {
    return <main className="fatal phone-gate" role="status"><p>{tr("web.phone.connecting")}</p></main>;
  }
  const unpaired = state === "refused" || state === "stale";
  const Sign = unpaired ? DeviceMobile : WifiSlash;
  return <main className="fatal phone-gate">
    <Sign size={28} />
    <h1>{tr(`web.phone.${state}`)}</h1>
    <p>{tr(`web.phone.${state}.hint`)}</p>
    {unpaired && <PasteAddress />}
    {(state === "away" || state === "lost") && <button type="button" className="button primary" onClick={retry}>
      {tr("web.retry")}</button>}
  </main>;
}

/** For the page on the home screen, which the camera cannot open. */
function PasteAddress() {
  const tr = useT();
  const [wrong, setWrong] = useState(false);
  return <form className="phone-paste" onSubmit={(event) => {
    event.preventDefault();
    const address = String(new FormData(event.currentTarget).get("address")).trim();
    const known = readInvitation(address);
    if (!known || new URL(address).origin !== location.origin) { setWrong(true); return; }
    location.assign(address);
    // The same page with another code only changes the fragment, which loads nothing.
    location.reload();
  }}>
    <input name="address" aria-label={tr("web.phone.paste")} placeholder={tr("web.phone.paste")}
      autoCapitalize="off" autoCorrect="off" spellCheck={false} onChange={() => setWrong(false)} />
    <button type="submit" className="button primary">{tr("web.phone.pair")}</button>
    {wrong && <p className="form-error" role="alert">{tr("web.phone.paste.wrong")}</p>}
  </form>;
}
