import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "../styles.css";
import "./phone.css";
import { browserLocale, setLocale } from "../i18n";
import { cachedTheme, paintTheme, systemTheme } from "../theme";
import { channelOf, readInvitation } from "./address";
import { Gate } from "./Gate";
import { Link } from "./link";
import { newKey } from "./noise";
import { PhoneApp } from "./PhoneApp";
import { forgetAccess, loadAccess, saveAccess } from "./store";

paintTheme(cachedTheme() ?? systemTheme());
setLocale(browserLocale());

const root = createRoot(document.getElementById("root")!);
const draw = (page: ReactNode) => root.render(<StrictMode>{page}</StrictMode>);
const nothing = () => undefined;

function dropCode(): void {
  const said = new URLSearchParams(location.hash.slice(1));
  said.delete("k");
  said.delete("i");
  history.replaceState(null, "", `${location.pathname}${String(said) && `#${said}`}`);
}

async function start(): Promise<void> {
  const channel = channelOf(location.pathname);
  const invitation = readInvitation(location.href);
  const known = await loadAccess(channel);
  if (!known && !invitation) {
    draw(<Gate state="refused" retry={nothing} />);
    return;
  }
  const access = known ?? { channel, computer: invitation!.computer, key: await newKey(true) };
  // Before the code is used up: it cannot be used again if the phone then keeps nothing.
  if (!known) await saveAccess(access);
  const link = new Link(access, invitation?.secret ?? "", () => {
    dropCode();
    // Without this the system may clear the key when the page was not used for a while.
    void navigator.storage?.persist?.().catch(nothing);
  });
  draw(<PhoneApp link={link} access={access} forget={() => forgetAccess(channel)} />);
  link.start();
}

draw(<Gate state="connecting" retry={nothing} />);
start().catch(() => draw(<Gate state="unsupported" retry={nothing} />));
