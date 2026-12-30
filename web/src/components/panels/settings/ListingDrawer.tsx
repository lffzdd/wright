import type { ReactNode } from "react";
import { useT } from "../../../i18n";
import { Drawer } from "../../ui/Drawer";
import { Icon } from "../../ui/Icon";
import { ListingHead, SourceLinks } from "./ListingCard";

/** Something that a plugin or a server starts or connects to: in a few words, and as it is. */
export type Program = { short: string; whole: string };

/** One plugin or server up close, before it is added and after. */
export function ListingDrawer({ name, title = name, by, about, code, website, problem, children, footer, onClose }: {
  name: string;
  /** What the window is called, where that is more than the name. */
  title?: string;
  by: string; about?: ReactNode; code?: string; website?: string; problem?: string;
  children: ReactNode; footer?: ReactNode; onClose: () => void;
}) {
  return <Drawer title={title} head={<ListingHead name={name} by={by} />} onClose={onClose} className="plugin-drawer" footer={footer}>
    {about && <p>{about}</p>}
    <SourceLinks code={code} website={website} />
    {problem && <p className="settings-problem" role="alert">{problem}</p>}
    {children}
  </Drawer>;
}

/** What it starts by itself. A single command shows as it is; several are one click away. */
export function Programs({ programs, hint }: { programs: Program[]; hint: string }) {
  const tr = useT();
  const short = [...new Set(programs.map((program) => program.short))];
  return <div className="plugin-programs">
    <Icon name="alert" size={15} />
    <div>
      {short.map((line) => <b key={line}>{line}</b>)}
      <span>{hint}</span>
      {programs.length === 1 ? <code>{programs[0].whole}</code>
        : <details><summary>{tr("web.plugins.whole_command")}</summary>
          <ul>{programs.map(({ whole }) => <li key={whole}><code>{whole}</code></li>)}</ul></details>}
    </div>
  </div>;
}
