import { useEffect, useRef, useState } from "react";
import { downloadText } from "../../app/browser";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { CheckIcon, CopyIcon, ShareIcon } from "../ui/chromeIcons";
import { conversationMarkdown, markdownFileName } from "./session";

/** Takes the whole conversation along: copied or as a file. The copy button turns into a tick once it is done. */
export function TakeConversation({ title, timeline }: { title: string; timeline: TimelineItem[] }) {
  const tr = useT();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const empty = !timeline.some((item) => item.kind === "text" && item.text?.trim());
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(conversationMarkdown(title, timeline, tr));
    } catch {
      return;
    }
    setCopied(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 2000);
  };
  const copyLabel = tr(copied ? "web.copied" : "web.copy_conversation");
  const downloadLabel = tr("web.download_conversation");
  return <>
    <button type="button" className="icon-button" aria-label={copyLabel} title={copyLabel} disabled={empty}
      onClick={() => void copy()}>{copied ? <CheckIcon /> : <CopyIcon />}</button>
    <button type="button" className="icon-button download-conversation" aria-label={downloadLabel} title={downloadLabel}
      disabled={empty} onClick={() => downloadText(markdownFileName(title), conversationMarkdown(title, timeline, tr))}>
      <ShareIcon /></button>
  </>;
}
