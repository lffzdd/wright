export type RunningSession = {
  session_id: string; title: string; project_root: string; own: boolean;
  state: "working" | "waiting" | "queued" | "idle" | "unknown";
};
export type Notice = { title: string; body: string; session: string };
export type Look = { sessions: RunningSession[]; notices: Notice[]; language: string };

const ANSWER_MS = 15_000;

/** The web interface as the app itself uses it, signed in with the address the console printed. */
export class Client {
  private readonly origin: string;
  private readonly token: string;
  private cookie = "";

  constructor(url: string) {
    const place = new URL(url);
    this.origin = place.origin;
    this.token = new URLSearchParams(place.hash.slice(1)).get("bootstrap") ?? "";
  }

  look(): Promise<Look> { return this.post("/desktop/look") as Promise<Look>; }

  /** Makes a folder a project, and the one the page shows when it loads. */
  async openFolder(path: string): Promise<void> {
    const project = await this.post("/workspaces", { path }) as { project_id: string };
    await this.post("/workspaces/select", { project_id: project.project_id });
  }

  private async post(path: string, body?: unknown): Promise<unknown> {
    if (!this.cookie) await this.signIn();
    const answer = await this.send(path, body);
    if (!answer.ok) throw new Error(await reason(answer));
    return answer.json();
  }

  private async signIn(): Promise<void> {
    const answer = await this.send("/auth/exchange", { token: this.token });
    if (!answer.ok) throw new Error(await reason(answer));
    this.cookie = answer.headers.getSetCookie().map((line) => line.split(";", 1)[0]).join("; ");
  }

  private send(path: string, body?: unknown): Promise<Response> {
    return fetch(`${this.origin}/api/v1${path}`, {
      method: "POST", body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(ANSWER_MS),
      headers: { Origin: this.origin, "Content-Type": "application/json", ...(this.cookie ? { Cookie: this.cookie } : {}) },
    });
  }
}

async function reason(answer: Response): Promise<string> {
  const detail = await answer.json().then((body: { detail?: unknown }) => body.detail, () => null);
  if (typeof detail === "string") return detail;
  const said = (detail as { message?: unknown } | null)?.message;
  return typeof said === "string" ? said : `HTTP ${answer.status}`;
}
