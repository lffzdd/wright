import { File } from "@phosphor-icons/react";
import type { CSSProperties, RefObject } from "react";
import { createPortal } from "react-dom";
import type { MentionItem, MentionMenu } from "./useMentionMenu";
import { highlightMentionPath } from "./mentionMenu";

const GAP_PX = 8;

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
  const style: CSSProperties = {
    left: anchor.left,
    width: anchor.width,
    bottom: Math.max(0, window.innerHeight - anchor.top + GAP_PX),
  };
  return createPortal(
    <div ref={listRef} className="mention-menu popup" style={style} role="listbox">
      <div className="pop-h">
        <span>{title}</span>
        <span>{hints}</span>
      </div>
      {menuError ? <p className="form-error" role="alert">{menuError}</p> : null}
      {results.map((item, index) => (
        <button
          type="button"
          className={`pop-i${index === menu.index ? " sel" : ""}`}
          role="option"
          aria-selected={index === menu.index}
          aria-label={item.label}
          key={item.id}
          onMouseDown={(event) => { event.preventDefault(); onPick(item); }}
        >
          {menu.kind === "file"
            ? <File className="ic" size={14} aria-hidden="true" />
            : <span className="ic" aria-hidden="true">/</span>}
          <span className="m">
            {menu.kind === "file" ? highlightMentionPath(item.label, menu.query) : item.label}
          </span>
          {item.hint ? <span className="d">{item.hint}</span> : null}
        </button>
      ))}
    </div>,
    document.body,
  );
}