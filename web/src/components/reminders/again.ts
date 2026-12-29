export type Again = { name: "minutes" | "hour" | "tomorrow"; at: number };

/** When one can be told again, in epoch seconds. */
export function againChoices(now: Date): Again[] {
  const seconds = Math.floor(now.getTime() / 1000);
  const morning = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9);
  return [
    { name: "minutes", at: seconds + 600 },
    { name: "hour", at: seconds + 3600 },
    { name: "tomorrow", at: Math.floor(morning.getTime() / 1000) },
  ];
}
