/** What the lists that the console asks for again and again answer when nothing is planned. */
export function idleAnswer(path: string): unknown {
  if (path.endsWith("/reminders") || path.endsWith("/schedules")) return [];
  if (path.endsWith("/works/recent")) return { schedules: [], tokens: {} };
  return undefined;
}
