import type { ReactNode } from "react";
import { useSideChat } from "../../app/useSideChat";
import { QuoteTargetContext, RevealQuoteContext } from "../quote/quoteContext";
import { QuotePopover } from "../quote/QuotePopover";
import { useStableHandler } from "../timeline/stable";
import { SideChatContext, type SideSettings } from "./sideContext";

/**
 * Holds the side conversation for the parts of the console inside it. What it streams renders the
 * panel only, not the console around it.
 */
export function SideChatScope({ children, settings, ...chatProps }: {
  children: ReactNode; settings: SideSettings;
} & Parameters<typeof useSideChat>[0]) {
  const chat = useSideChat(chatProps);
  const reveal = useStableHandler(chat.reveal);
  return <SideChatContext.Provider value={{ chat, settings }}>
    <RevealQuoteContext.Provider value={reveal ?? null}>
      <QuoteTargetContext.Provider value={chat.quoteTarget}>{children}</QuoteTargetContext.Provider>
      {chatProps.live && <QuotePopover onQuote={chat.quote} />}
    </RevealQuoteContext.Provider>
  </SideChatContext.Provider>;
}
