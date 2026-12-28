import { useT } from "../../i18n";
import { Icon } from "../ui/Icon";
import { UpdatePill } from "./UpdatePill";

/** The controls at the foot of the sidebar. */
export function RailFooter({ ready, dark, settingsShown, settingsShortcut, onTheme, onSettings, onUpdate }: {
  /** Whether the page may ask the server. */
  ready: boolean;
  dark: boolean;
  settingsShown: boolean;
  settingsShortcut: string;
  onTheme: () => void;
  onSettings: (trigger: HTMLElement) => void;
  onUpdate: () => void;
}) {
  const tr = useT();
  return <>
    <UpdatePill enabled={ready} open={onUpdate} />
    <button type="button" className="icon-button" data-tip={tr("web.theme")} aria-label={tr("web.theme")} onClick={onTheme}>
      <Icon name={dark ? "sun" : "moon"} />
    </button>
    <button type="button" className="icon-button settings-trigger" aria-haspopup="dialog" aria-expanded={settingsShown}
      aria-label={tr("web.settings")} data-tip={`${tr("web.settings")} (${settingsShortcut})`}
      onClick={(event) => onSettings(event.currentTarget)}><Icon name="sliders" /></button>
  </>;
}
