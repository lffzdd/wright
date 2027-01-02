import { ChatCircle, File } from "@phosphor-icons/react";
import { Fragment, type CSSProperties, type RefObject } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { WorkIcon } from "../works/WorkIcon";
import type { MentionItem, MentionMenu } from "./useMentionMenu";
import { highlightMentionPath } from "./mentionMenu";

const GAP_PX = 8;

function MentionIcon({ item }: { item: MentionItem }) {
  if (item.group === "preset") return <WorkIcon work={item.work} />;
  const Shown = item.group === "conversation" ? ChatCircle : File;
  return <Shown className="ic" size={14} aria-hidden="true" />;
}

export function MentionPopup({ menu, results, menuError, listRef, anchor, title, hints, onPick }: {
  menu: MentionMenu;
  results: MentionItem[];
  menuError: string;
  listRef: RefObject<HTMLDivElement | null>;
  anchor: DOMRect;
  title: string;
  hints: string;
  onPick: (item: MentionItem) => void;
}) {
  const tr = useT();
  const mixed = results.some((item) => item.group && item.group !== "file");
  const style: CSSProperties = {
    left: anchor.left,
    width: anchor.width,
    bottom: Math.max(0, window.innerHeight - anchor.top + GAP_PX),
  };
  return createPortal(
    <div ref={listRef} className="mention-menu popup" style={style} role="listbox">
      <div className="pop-h">
        <span>{mixed ? tr(`web.mention.${results[0].group}`) : title}</span>
        <span className="hint-k">{hints}</span>
      </div>
      {menuError ? <p className="form-error" role="alert">{menuError}</p> : null}
      {results.map((item, index) => <Fragment key={item.id}>
        {mixed && index > 0 && item.group !== results[index - 1].group
          && <div className="pop-group" role="presentation">{tr(`web.mention.${item.group}`)}</div>}
        <button
          type="button"
          data-group={item.group}
          className={`pop-i${index === menu.index ? " sel" : ""}`}
          role="option"
          aria-selected={index === menu.index}
          aria-label={item.label}
          onMouseDown={(event) => { event.preventDefault(); onPick(item); }}
        >
          {menu.kind === "file" && <MentionIcon item={item} />}
          <span className="m">
            {menu.kind === "file" ? highlightMentionPath(item.label, menu.query) : item.label}
          </span>
          {item.hint ? <span className="d">{item.hint}</span> : null}
        </button>
      </Fragment>)}
    </div>,
    document.body,
  );
}