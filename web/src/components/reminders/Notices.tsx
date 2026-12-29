import type { ComponentProps } from "react";
import type { consoleSettings } from "../../app/consoleSettings";
import { useConsoleNotifications } from "../../app/useConsoleNotifications";
import type { SessionSummary } from "../../types";
import { Reminders } from "./Reminders";

/** What the console tells by itself: how the sessions went, and the reminders that are due. */
export function Notices({ ui, sessions, ...rest }: {
  ui: ReturnType<typeof consoleSettings>; sessions: SessionSummary[];
} & Omit<ComponentProps<typeof Reminders>, "notify" | "sessions">) {
  useConsoleNotifications(sessions, ui.notifications, ui.approvalSound);
  return <Reminders notify={ui.notifications} sessions={sessions} {...rest} />;
}
