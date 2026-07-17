import axios from "axios";
import { parseSSE } from "./lib/sse";

const API_BASE = "/api";

const api = axios.create({
  baseURL: API_BASE,
  timeout: 60000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      const token = localStorage.getItem("token");
      localStorage.removeItem("token");
      localStorage.removeItem("user");

      const isInIframe = window.self !== window.top;
      if (isInIframe) {
        // Notify parent to refresh token, only if we had a token
        if (token) {
          window.parent.postMessage({ type: "QUOTA_AUTH_EXPIRED" }, "*");
        }
        return Promise.reject(error);
      }

      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

export default api;

/**
 * 流式 chat：调用 POST /api/agent/sessions/{id}/chat/stream，
 * 通过 SSE 协议把每个事件（assistant_delta / tool_call / tool_result / ...）
 * 回调给 onEvent(event, data)。
 */
export async function streamChat(sessionId, body, onEvent) {
  const token = localStorage.getItem("token");
  const resp = await fetch(`${API_BASE}/agent/sessions/${sessionId}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`stream failed: ${resp.status}`);
  }
  await parseSSE(resp, onEvent);
}
