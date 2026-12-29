import type { ScheduledRuns } from "../../app/useScheduledRuns";

/** For tests: a project whose schedules never ran. */
export const noRuns = (): ScheduledRuns => ({
  schedules: [], tokens: {}, see: () => undefined, open: async () => undefined,
});
