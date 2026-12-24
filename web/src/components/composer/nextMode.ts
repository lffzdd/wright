/**
 * What Shift+Tab changes: ask first, edit freely, plan, and round again, as in
 * the terminal (`next_mode` in session/controls.py). Auto review and full auto
 * are not on the way. While a turn runs only the first two can take turns; the
 * server explains anything else.
 */
export function nextMode(
  interaction: string, permission: string, working: boolean,
): { interaction_mode?: string; permission_mode?: string } {
  if (interaction !== "agent" || permission === "plan") {
    const back = permission === "acceptEdits" || permission === "plan" ? "default" : permission;
    return { interaction_mode: "agent", permission_mode: back };
  }
  if (permission === "default") return { permission_mode: "acceptEdits" };
  if (working && permission === "acceptEdits") return { permission_mode: "default" };
  return { interaction_mode: "plan" };
}
