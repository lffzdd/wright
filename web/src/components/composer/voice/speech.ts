import { ApiError, json, readFailure } from "../../../api";
import { transport } from "../../../transport";

export const speech = {
  /** Who a recording would go to; fails with the reason when none can be made. */
  model: (projectId: string | null) =>
    json<{ provider: string; model: string }>(
      `/api/v1/voice${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`,
    ),
  /** Sends a WAV recording and gets what was said. */
  writeDown: async (audio: Blob, sessionId: string, projectId: string | null): Promise<{ text: string }> => {
    const body = new FormData();
    body.append("file", new File([audio], "recording.wav", { type: "audio/wav" }));
    body.append("session_id", sessionId);
    if (projectId) body.append("project_id", projectId);
    const response = await transport().request("/api/v1/voice", { method: "POST", credentials: "same-origin", body });
    if (!response.ok) throw new ApiError((await readFailure(response)).message, response.status);
    return response.json();
  },
};
