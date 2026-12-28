import type { Transport } from "../transport";

const KEY = "wright.phone.preferences";
const PATH = "/api/v1/preferences";
/** Until this phone chooses for itself it follows its own system, not the computer's window. */
const START = { theme_saved: false, interface_language_saved: false, inspector_open: false, sidebar_open: true };

function chosen(): Record<string, unknown> {
  try {
    return { ...START, ...JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, unknown> };
  } catch {
    return START;
  }
}

/** How the page looks is this phone's own matter: such choices stay here and do not reach the computer. */
export function withOwnPreferences(request: Transport["request"]): Transport["request"] {
  let shared: Record<string, unknown> = {};
  const answer = () => Response.json({ ...shared, ...chosen() });
  return async (path, init) => {
    if (path !== PATH) return request(path, init);
    if ((init?.method ?? "GET") === "GET") {
      const response = await request(path, init);
      if (!response.ok) return response;
      shared = await response.json() as Record<string, unknown>;
      return answer();
    }
    const change = JSON.parse(String(init?.body)) as Record<string, unknown>;
    if ("interface_language" in change) change.interface_language_saved = true;
    if ("theme" in change) change.theme_saved = change.theme !== "system";
    if (change.theme === "system") delete change.theme;
    try {
      localStorage.setItem(KEY, JSON.stringify({ ...chosen(), ...change }));
    } catch { /* storage unavailable: it holds until the page is closed */ }
    return answer();
  };
}
