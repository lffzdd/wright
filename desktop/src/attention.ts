import { EventEmitter } from "node:events";
import type { Client, Look, Notice, RunningSession } from "./client.js";

const LOOK_MS = 3_000;
/** So many looks without an answer mean that the console is gone. */
const SILENT = 3;

/** Asks again and again what runs. Emits `look` with it, `notice` for what is worth telling, and `silent`. */
export class Attention extends EventEmitter<{ look: [look: Look]; notice: [notice: Notice]; silent: [] }> {
  private timer: NodeJS.Timeout | undefined;
  private client: Client | null = null;
  private missed = 0;
  sessions: RunningSession[] = [];

  constructor(private readonly every = LOOK_MS) { super(); }

  follow(client: Client): void {
    this.stop();
    this.client = client;
    this.missed = 0;
    void this.look();
  }

  stop(): void {
    clearTimeout(this.timer);
    this.client = null;
  }

  /** Now, for example before the person quits. */
  async look(): Promise<void> {
    const { client } = this;
    if (!client) return;
    clearTimeout(this.timer);
    // Only a missing answer counts as silence, not a failure of whoever listens here.
    const found = await client.look().catch(() => null);
    if (this.client !== client) return;
    this.missed = found ? 0 : this.missed + 1;
    if (this.missed >= SILENT) {
      this.stop();
      this.emit("silent");
      return;
    }
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { void this.look(); }, this.every);
    if (!found) return;
    this.sessions = found.sessions;
    this.emit("look", found);
    for (const notice of found.notices) this.emit("notice", notice);
  }
}

const BUSY = new Set<RunningSession["state"]>(["working", "waiting", "queued"]);

/** What stops when the app takes its console with it. */
export function wouldStop(sessions: RunningSession[]): RunningSession[] {
  return sessions.filter((session) => session.own && BUSY.has(session.state));
}

export function busy(sessions: RunningSession[]): RunningSession[] {
  return sessions.filter((session) => BUSY.has(session.state));
}

export function waiting(sessions: RunningSession[]): number {
  return sessions.filter((session) => session.state === "waiting").length;
}
