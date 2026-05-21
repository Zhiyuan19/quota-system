"use client";

import { create } from "zustand";
import type { CitationPayload } from "@/types/chat";

interface OptimisticMessage {
  id: string;
  content: string;
  images?: string[];
}

interface ConversationState {
  activeConversationId: string | null;
  streamingMessageId: string | null;
  streamingContent: string;
  streamingReasoningContent: string;
  streamingCitations: Record<string, CitationPayload>;
  isReasoningStreaming: boolean;
  optimisticUserMessage: OptimisticMessage | null;
  isWaitingForReply: boolean;

  setActiveConversation: (id: string | null) => void;
  addOptimisticUserMessage: (content: string, images?: string[]) => void;
  clearOptimisticMessage: () => void;
  setWaitingForReply: (waiting: boolean) => void;
  startStreaming: (messageId: string) => void;
  appendStreamingContent: (chunk: string) => void;
  appendReasoningContent: (chunk: string) => void;
  mergeStreamingCitations: (citations: Record<string, CitationPayload>) => void;
  finishStreaming: () => void;
  resetStream: () => void;
}

export const useConversationStore = create<ConversationState>((set) => ({
  activeConversationId: null,
  streamingMessageId: null,
  streamingContent: "",
  streamingReasoningContent: "",
  streamingCitations: {},
  isReasoningStreaming: false,
  optimisticUserMessage: null,
  isWaitingForReply: false,

  setActiveConversation: (id) => set({ activeConversationId: id }),

  addOptimisticUserMessage: (content, images) => {
    console.log("[store] addOptimisticUserMessage, setting isWaitingForReply=true, timestamp:", Date.now());
    set({
      optimisticUserMessage: { id: `optimistic-${Date.now()}`, content, images },
      isWaitingForReply: true,
    });
  },

  clearOptimisticMessage: () =>
    set({ optimisticUserMessage: null, isWaitingForReply: false }),

  setWaitingForReply: (waiting) => set({ isWaitingForReply: waiting }),

  startStreaming: (messageId) => {
    console.log("[store] startStreaming called, messageId:", messageId, "timestamp:", Date.now());
    set((state) => ({
      streamingMessageId: messageId,
      streamingContent: state.streamingContent,
      isReasoningStreaming: true,
    }));
  },

  appendStreamingContent: (chunk) =>
    set((state) => {
      const newContent = state.streamingContent + chunk;
      // console.log("[store] streamingContent updated, total length:", newContent.length);
      return { streamingContent: newContent, isWaitingForReply: false, isReasoningStreaming: false };
    }),

  appendReasoningContent: (chunk) =>
    set((state) => {
      const newContent = state.streamingReasoningContent + chunk;
      // console.log("[store] streamingReasoningContent updated, total length:", newContent.length);
      return { streamingReasoningContent: newContent, isWaitingForReply: false };
    }),

  mergeStreamingCitations: (citations) =>
    set((state) => ({
      streamingCitations: { ...state.streamingCitations, ...citations },
    })),

  finishStreaming: () =>
    set({
      streamingMessageId: null,
      streamingContent: "",
      streamingReasoningContent: "",
      streamingCitations: {},
      isReasoningStreaming: false,
    }),

  resetStream: () =>
    set({
      streamingMessageId: null,
      streamingContent: "",
      streamingReasoningContent: "",
      streamingCitations: {},
      isReasoningStreaming: false,
      optimisticUserMessage: null,
      isWaitingForReply: false,
    }),
}));
