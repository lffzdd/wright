/** The names of the schedules that go on in a conversation, and so end when it is deleted. */
export function endingSchedules(rows: Array<Record<string, unknown>>, sessionId: string): string[] {
  return rows
    .filter((row) => row.action === "here" && row.session_id === sessionId && (row.status === "active" || row.status === "paused"))
    .map((row) => String(row.name));
}
