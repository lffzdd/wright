import { useEffect, useRef, useState } from "react";
import { downloadText } from "../../app/browser";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { CheckIcon, CopyIcon, DotsIcon, ShareIcon } from "../ui/chromeIcons";
import { MenuButton } from "../ui/Menu";
import { conversationMarkdown, markdownFileName } from "./session";

/** Takes the whole conversation along: copied or as a file. The button turns into a tick once it is copied. */
export function ConversationMenu({ title, timeline }: { title: string; timeline: TimelineItem[] }) {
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
  const label = tr(copied ? "web.copied" : "web.conversation_menu");
  return <MenuButton label={label} title={label} items={[
    { label: tr("web.copy_conversation"), icon: <CopyIcon />, disabled: empty, onSelect: () => void copy() },
    {
      label: tr("web.download_conversation"), icon: <ShareIcon />, disabled: empty,
      onSelect: () => downloadText(markdownFileName(title), conversationMarkdown(title, timeline, tr)),
    },
  ]}>{copied ? <CheckIcon /> : <DotsIcon size={16} />}</MenuButton>;
}
