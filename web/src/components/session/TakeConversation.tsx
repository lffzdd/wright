import { downloadText } from "../../app/browser";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { CheckIcon, CopyIcon, ShareIcon } from "../ui/chromeIcons";
import { conversationMarkdown, markdownFileName } from "./session";

/** Takes the whole conversation along: copied or as a file. The copy button turns into a tick once it is done. */
export function TakeConversation({ title, timeline }: { title: string; timeline: TimelineItem[] }) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback(2000);
  const empty = !timeline.some((item) => item.kind === "text" && item.text?.trim());
  const copyLabel = tr(copied ? "web.copied" : "web.copy_conversation");
  const downloadLabel = tr("web.download_conversation");
  return <>
    <button type="button" className="icon-button" aria-label={copyLabel} data-tip={copyLabel} data-tip-pos="bottom"
      disabled={empty} onClick={() => void copy(conversationMarkdown(title, timeline, tr))}>
      {copied ? <CheckIcon /> : <CopyIcon />}</button>
    <button type="button" className="icon-button download-conversation" aria-label={downloadLabel}
      data-tip={downloadLabel} data-tip-pos="bottom" disabled={empty}
      onClick={() => downloadText(markdownFileName(title), conversationMarkdown(title, timeline, tr))}>
      <ShareIcon /></button>
  </>;
}
