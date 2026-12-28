import type { ReactNode } from "react";
import { usePageMarks } from "../../app/usePageMarks";
import { useSideChats } from "../../app/useSideChats";
import { PageMarksContext } from "../inspector/page/pageMarks";
import { QuoteTargetContext, RevealQuoteContext } from "../quote/quoteContext";
import { QuotePopover } from "../quote/QuotePopover";
import { useStableHandler } from "../timeline/stable";
import { SideChatContext, type SideSettings } from "./sideContext";

/** Holds the side conversations for the parts of the console inside it. Each streams into its own tab. */
export function SideChatScope({ children, settings, ...props }: {
  children: ReactNode; settings: SideSettings;
} & Parameters<typeof useSideChats>[0]) {
  const chats = useSideChats(props);
  const marks = usePageMarks(props.mainId, props.live, props.drafts);
  const reveal = useStableHandler(chats.reveal);
  return <SideChatContext.Provider value={{ chats, settings }}>
    <RevealQuoteContext.Provider value={reveal ?? null}>
      <QuoteTargetContext.Provider value={chats.quoteTarget}>
        <PageMarksContext.Provider value={marks}>{children}</PageMarksContext.Provider>
      </QuoteTargetContext.Provider>
      {props.live && <QuotePopover onQuote={chats.quote} />}
    </RevealQuoteContext.Provider>
  </SideChatContext.Provider>;
}
