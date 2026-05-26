import Cookies from "js-cookie";
import type { ChatSendRequest, CitationPayload, SSEEvent } from "@/types/chat";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "/api";

export interface SSECallbacks {
  onMeta: (data: { conversationId: string; messageId: string }) => void;
  onReasoning?: (chunk: string) => void;
  onContent: (chunk: string) => void;
  onCitations?: (citations: Record<string, CitationPayload>) => void;
  onToolCall?: (toolCall: { id: string; name: string; arguments: string }) => void;
  onToolResult?: (toolResult: { name: string; content: string }) => void;
  onError: (error: string) => void;
  onDone: () => void;
}

function parseSSELine(line: string): SSEEvent | null {
  if (!line.startsWith("data:")) return null;
  const jsonStr = line.slice(5).trim();
  if (jsonStr === "[DONE]") return null;
  try {
    return JSON.parse(jsonStr) as SSEEvent;
  } catch {
    return null;
  }
}

export async function sendChatMessage(
  params: ChatSendRequest,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<void> {
  const token = Cookies.get("accessToken");

  const response = await fetch(`${API_BASE_URL}/chat/send`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(params),
    signal,
  });

  if (!response.ok) {
    const errorText = await response.text();
    callbacks.onError(errorText || `HTTP ${response.status}`);
    return;
  }

  const reader = response.body?.getReader();
  if (!reader) {
    callbacks.onError("No response body");
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;

        // console.log("[SSE] raw line:", trimmed);

        if (trimmed === "data: [DONE]") {
          callbacks.onDone();
          return;
        }

        const event = parseSSELine(trimmed);
        // console.log("[SSE] parsed event:", event);
        if (!event) continue;

        switch (event.type) {
          case "meta":
            console.log("[SSE] meta event, calling onMeta");
            callbacks.onMeta({
              conversationId: event.conversationId,
              messageId: event.messageId,
            });
            break;
          case "reasoning":
            callbacks.onReasoning?.(event.content);
            break;
          case "content":
            callbacks.onContent(event.content);
            break;
          case "citations":
            callbacks.onCitations?.(event.citations);
            break;
          case "tool_call":
            callbacks.onToolCall?.(event.toolCall);
            break;
          case "tool_result":
            callbacks.onToolResult?.(event.toolResult);
            break;
          case "error":
            callbacks.onError(event.error);
            return;
        }
      }
    }

    callbacks.onDone();
  } finally {
    reader.releaseLock();
  }
}

export async function regenerateChat(
  conversationId: string,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<void> {
  const token = Cookies.get("accessToken");

  const response = await fetch(`${API_BASE_URL}/chat/regenerate`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ conversationId }),
    signal,
  });

  if (!response.ok) {
    const errorText = await response.text();
    callbacks.onError(errorText || `HTTP ${response.status}`);
    return;
  }

  const reader = response.body?.getReader();
  if (!reader) {
    callbacks.onError("No response body");
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;

        console.log("[SSE] raw line:", trimmed);

        if (trimmed === "data: [DONE]") {
          callbacks.onDone();
          return;
        }

        const event = parseSSELine(trimmed);
        console.log("[SSE] parsed event:", event);
        if (!event) continue;

        switch (event.type) {
          case "meta":
            console.log("[SSE] meta event, calling onMeta");
            callbacks.onMeta({
              conversationId: event.conversationId,
              messageId: event.messageId,
            });
            break;
          case "reasoning":
            callbacks.onReasoning?.(event.content);
            break;
          case "content":
            callbacks.onContent(event.content);
            break;
          case "citations":
            callbacks.onCitations?.(event.citations);
            break;
          case "tool_call":
            callbacks.onToolCall?.(event.toolCall);
            break;
          case "tool_result":
            callbacks.onToolResult?.(event.toolResult);
            break;
          case "error":
            callbacks.onError(event.error);
            return;
        }
      }
    }

    callbacks.onDone();
  } finally {
    reader.releaseLock();
  }
}
