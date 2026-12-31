import { useId, useState, type ReactNode } from "react";
import { Icon } from "../../ui/Icon";

/** A setting that takes room to edit: one line with what it holds, and the rest once it is opened. */
export function FoldRow({ name, icon, tag, says, side, setting, children }: {
  name: string; icon?: ReactNode; tag?: ReactNode; says: string;
  /** Beside the line while it is open. */
  side?: ReactNode;
  setting?: string; children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const body = useId();
  return <div className={`settings-row fold-row${open ? " open" : ""}`} data-setting={setting}>
    <div className="fold-head">
      <button type="button" className="fold-name" aria-expanded={open} aria-controls={open ? body : undefined}
        onClick={() => setOpen(!open)}>
        {icon}<span className="row-t">{name}</span>{tag}
        <span className="fold-says">{says}</span>
        <Icon name="chevron" size={13} className={open ? "turned" : ""} />
      </button>
      {open && side}
    </div>
    {open && <div id={body} className="fold-body">{children}</div>}
  </div>;
}
