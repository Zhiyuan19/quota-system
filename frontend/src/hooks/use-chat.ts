"use client";

import { useState, useCallback, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { sendChatMessage, regenerateChat } from "@/lib/api/chat";
import { useConversationStore } from "@/stores/conversation-store";

interface UseChatOptions {
  conversationId?: string;
  expertId?: string;
  onConversationCreated?: (id: string) => void;
}

export function useChat(options: UseChatOptions = {}) {
  const { conversationId, expertId, onConversationCreated } = options;

  const [isStreaming, setIsStreaming] = useState(false);
  const [streamContent, setStreamContent] = useState("");
  const abortControllerRef = useRef<AbortController | null>(null);

  const queryClient = useQueryClient();
  const router = useRouter();
  const {
    addOptimisticUserMessage,
    clearOptimisticMessage,
    startStreaming,
    appendStreamingContent,
    appendReasoningContent,
    mergeStreamingCitations,
    addToolCall,
    addToolResult,
    finishStreaming,
    resetStream,
  } = useConversationStore();

  const send = useCallback(
    async (content: string, modelConfigId?: string, images?: string[]) => {
      if (!content.trim() || isStreaming) return;

      setIsStreaming(true);
      setStreamContent("");
      abortControllerRef.current = new AbortController();

      addOptimisticUserMessage(content.trim(), images);

      let currentConversationId = conversationId;

      try {
        await sendChatMessage(
          {
            conversationId,
            content: content.trim(),
            images,
            expertId,
            modelConfigId,
          },
          {
            onMeta: ({ conversationId: newId, messageId }) => {
              console.log("[onMeta] received, messageId:", messageId, "timestamp:", Date.now());
              startStreaming(messageId);
              if (!conversationId && newId) {
                currentConversationId = newId;
                onConversationCreated?.(newId);
                router.push(`/chat/${newId}`);
              }
            },
            onReasoning: (chunk) => {
              appendReasoningContent(chunk);
            },
            onContent: (chunk) => {
              setStreamContent((prev) => prev + chunk);
              appendStreamingContent(chunk);
            },
            onCitations: (citations) => {
              mergeStreamingCitations(citations);
            },
            onToolCall: (toolCall) => {
              addToolCall(toolCall);
            },
            onToolResult: (toolResult) => {
              addToolResult(toolResult);
            },
            onDone: async () => {
              clearOptimisticMessage();
              if (currentConversationId) {
                await queryClient.invalidateQueries({
                  queryKey: ["messages", currentConversationId],
                });
                queryClient.invalidateQueries({
                  queryKey: ["conversations"],
                });
                // Title is generated asynchronously on the server; refetch list after a delay to pick it up
                if (!conversationId) {
                  setTimeout(() => {
                    queryClient.invalidateQueries({
                      queryKey: ["conversations"],
                    });
                  }, 2500);
                }
              }
              finishStreaming();
            },
            onError: (error) => {
              toast.error(error || "发送失败");
              resetStream();
            },
          },
          abortControllerRef.current.signal
        );
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          toast.error("发送失败，请重试");
        }
        resetStream();
      } finally {
        setIsStreaming(false);
        abortControllerRef.current = null;
      }
    },
    [
      conversationId,
      expertId,
      isStreaming,
      onConversationCreated,
      router,
      queryClient,
      addOptimisticUserMessage,
      clearOptimisticMessage,
      startStreaming,
      appendReasoningContent,
      appendStreamingContent,
      mergeStreamingCitations,
      addToolCall,
      addToolResult,
      finishStreaming,
      resetStream,
    ]
  );

  const regenerate = useCallback(async () => {
    if (!conversationId || isStreaming) return;

    setIsStreaming(true);
    setStreamContent("");
    abortControllerRef.current = new AbortController();

    try {
      await regenerateChat(
        conversationId,
        {
          onMeta: ({ messageId }) => {
            startStreaming(messageId);
          },
          onReasoning: (chunk) => {
            appendReasoningContent(chunk);
          },
          onContent: (chunk) => {
            setStreamContent((prev) => prev + chunk);
            appendStreamingContent(chunk);
          },
          onCitations: (citations) => {
            mergeStreamingCitations(citations);
          },
          onToolCall: (toolCall) => {
            addToolCall(toolCall);
          },
          onToolResult: (toolResult) => {
            addToolResult(toolResult);
          },
          onDone: async () => {
            await queryClient.invalidateQueries({
              queryKey: ["messages", conversationId],
            });
            finishStreaming();
          },
          onError: (error) => {
            toast.error(error || "重新生成失败");
            resetStream();
          },
        },
        abortControllerRef.current.signal
      );
    } catch (error) {
      if ((error as Error).name !== "AbortError") {
        toast.error("重新生成失败，请重试");
      }
      resetStream();
    } finally {
      setIsStreaming(false);
      abortControllerRef.current = null;
    }
  }, [
    conversationId,
    isStreaming,
    queryClient,
    startStreaming,
    appendReasoningContent,
    appendStreamingContent,
    mergeStreamingCitations,
    addToolCall,
    addToolResult,
    finishStreaming,
    resetStream,
  ]);

  const stop = useCallback(() => {
    abortControllerRef.current?.abort();
    setIsStreaming(false);
    finishStreaming();
  }, [finishStreaming]);

  return {
    send,
    regenerate,
    stop,
    isStreaming,
    streamContent,
  };
}
