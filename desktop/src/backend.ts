import { spawn, type ChildProcess } from "node:child_process";
import { EventEmitter } from "node:events";
import { createServer } from "node:net";
import type { Command } from "./runtime.js";

/** What Wright ends with when no folder was ever opened in it. */
const NO_PROJECT_YET = 3;
const START_MS = 90_000;
const END_MS = 12_000;
/** A console that fails this often in this time does not come back by itself. */
const CRASHES = 5;
const CRASH_MS = 600_000;
const LOG_CHARS = 20_000;

export type Started =
  | { kind: "ready"; url: string }
  /** The person has to pick a folder first. */
  | { kind: "no-project" };

export class StartError extends Error {
  constructor(message: string, readonly output: string) { super(message); }
}

type Settings = {
  command: () => Command;
  environment: () => Promise<NodeJS.ProcessEnv>;
  port: () => Promise<number>;
  cwd: string;
  startMs?: number;
  endMs?: number;
};

/**
 * The `wright` process behind the window. It is told that the app is gone by the end of its input,
 * which the system sees to also when the app is killed.
 *
 * Emits `ready` with the address after a restart, and `failed` with a StartError when it stays down.
 */
export class Backend extends EventEmitter<{ ready: [url: string]; failed: [error: StartError] }> {
  private child: ChildProcess | null = null;
  private crashes: number[] = [];
  private workspace: string | undefined;
  private ending = false;
  private log = "";
  /** False when Wright already ran in the background and only told its address. */
  owned = false;

  constructor(private readonly settings: Settings) { super(); }

  /** The end of what the process said, for a person who has to find out why it failed. */
  get output(): string { return this.log; }

  async start(workspace?: string): Promise<Started> {
    this.workspace = workspace;
    this.ending = false;
    const [environment, port] = await Promise.all([this.settings.environment(), this.settings.port()]);
    const { program, args, env } = this.settings.command();
    const place = workspace ? ["--workspace", workspace] : [];
    this.log = "";
    const child = spawn(program, [...args, "--ui", "web", "--no-open", "--desktop", "--web-port", String(port), ...place], {
      cwd: this.settings.cwd, env: { ...environment, ...env, PYTHONUNBUFFERED: "1" },
      stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
    });
    this.child = child;
    // It may end before it reads what it is told.
    child.stdin?.on("error", () => undefined);
    return new Promise((resolve, reject) => {
      let settled = false;
      const settle = (finish: () => void) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        finish();
      };
      const fail = (message: string) => settle(() => reject(new StartError(message, this.log)));
      const timer = setTimeout(() => { child.kill("SIGKILL"); fail("timeout"); }, this.settings.startMs ?? START_MS);
      const listen = (chunk: Buffer) => {
        this.log = (this.log + chunk.toString()).slice(-LOG_CHARS);
        const url = /Wright Web: (\S+)\s/.exec(this.log)?.[1];
        if (!url) return;
        settle(() => {
          this.owned = child.exitCode === null;
          resolve({ kind: "ready", url });
        });
      };
      child.stdout?.on("data", listen);
      child.stderr?.on("data", listen);
      child.on("error", (error) => fail(error.message));
      child.on("close", (code) => {
        if (this.child !== child) return;
        this.child = null;
        // Ended in order after it told an address: the one in the background serves it.
        if (settled && code === 0) { this.owned = false; return; }
        if (code === NO_PROJECT_YET) settle(() => resolve({ kind: "no-project" }));
        else if (!settled) fail(`exit ${code ?? "signal"}`);
        else if (!this.ending) this.comeBack();
      });
    });
  }

  /** Starts it again, for example when the console in the background has ended. */
  restart(): void {
    this.start(this.workspace).then((started) => {
      if (started.kind === "ready") this.emit("ready", started.url);
    }, (error: StartError) => {
      if (!this.ending) this.emit("failed", error);
    });
  }

  private comeBack(): void {
    const now = Date.now();
    this.crashes = [...this.crashes.filter((moment) => now - moment < CRASH_MS), now];
    if (this.crashes.length >= CRASHES) this.emit("failed", new StartError("crashes", this.log));
    else setTimeout(() => { if (!this.ending) this.restart(); }, 500 * this.crashes.length);
  }

  /** Lets it end in order: its sessions are saved. */
  async end(): Promise<void> {
    this.ending = true;
    const child = this.child;
    if (!child || child.exitCode !== null) return;
    const ended = new Promise<void>((resolve) => { child.once("close", () => resolve()); });
    child.stdin?.end();
    const late = setTimeout(() => child.kill("SIGKILL"), this.settings.endMs ?? END_MS);
    await ended;
    clearTimeout(late);
  }

  /** Leaves it working; the next start finds it. */
  async leave(): Promise<void> {
    this.ending = true;
    const child = this.child;
    if (!child || child.exitCode !== null) return;
    await new Promise<void>((resolve) => { child.stdin?.end("leave\n", () => resolve()); });
    child.unref();
  }
}

/** Whether nothing listens there. */
export function portFree(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const probe = createServer();
    probe.once("error", () => resolve(false));
    probe.listen(port, "127.0.0.1", () => probe.close(() => resolve(true)));
  });
}

/** A port nothing uses right now. */
export function anyPort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      const port = typeof address === "object" && address ? address.port : 0;
      probe.close(() => resolve(port));
    });
  });
}
