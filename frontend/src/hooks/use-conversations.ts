"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import {
  useQuery,
  useMutation,
  useQueryClient,
  useInfiniteQuery,
} from "@tanstack/react-query";
import { conversationsApi } from "@/lib/api/conversations";
import type { CreateConversationRequest, Conversation } from "@/types/chat";

export function useConversations(pageSize = 20) {
  return useInfiniteQuery({
    queryKey: ["conversations"],
    queryFn: ({ pageParam = 1 }) =>
      conversationsApi.list({ page: pageParam, pageSize }),
    getNextPageParam: (lastPage) => {
      // 后端异常返回或网络错误时，lastPage 可能为 undefined，需做防御处理
      if (
        !lastPage ||
        lastPage.page == null ||
        lastPage.pageSize == null ||
        lastPage.total == null
      ) {
        return undefined;
      }
      return lastPage.page * lastPage.pageSize < lastPage.total
        ? lastPage.page + 1
        : undefined;
    },
    initialPageParam: 1,
    gcTime: 1000 * 60 * 30, // 30 分钟内不回收缓存，切页面再回来不倒空
  });
}

export function useConversation(id: string | undefined) {
  return useQuery({
    queryKey: ["conversation", id],
    queryFn: () => conversationsApi.get(id!),
    enabled: !!id,
  });
}

export function useCreateConversation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data?: CreateConversationRequest) =>
      conversationsApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
}

export function useUpdateConversation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      conversationsApi.update(id, { title }),
    onSuccess: (_, { id }) => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      queryClient.invalidateQueries({ queryKey: ["conversation", id] });
    },
  });
}

export function useDeleteConversation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => conversationsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
}

export function useMessages(conversationId: string | undefined) {
  return useInfiniteQuery({
    queryKey: ["messages", conversationId],
    queryFn: ({ pageParam = 1 }) =>
      conversationsApi.messages(conversationId!, { page: pageParam }),
    getNextPageParam: (lastPage) => {
      if (
        !lastPage ||
        lastPage.page == null ||
        lastPage.pageSize == null ||
        lastPage.total == null
      ) {
        return undefined;
      }
      return lastPage.page * lastPage.pageSize < lastPage.total
        ? lastPage.page + 1
        : undefined;
    },
    initialPageParam: 1,
    enabled: !!conversationId,
  });
}

export function useSearchConversations(debounceMs = 300) {
  const [keyword, setKeyword] = useState("");
  const [debouncedKeyword, setDebouncedKeyword] = useState("");
  const [results, setResults] = useState<Conversation[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedKeyword(keyword);
    }, debounceMs);
    return () => clearTimeout(timer);
  }, [keyword, debounceMs]);

  useEffect(() => {
    if (!debouncedKeyword.trim()) {
      setResults([]);
      setIsLoading(false);
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setIsLoading(true);
    conversationsApi
      .search({ keyword: debouncedKeyword, pageSize: 50 })
      .then((res) => {
        if (!controller.signal.aborted) {
          setResults(res.items);
        }
      })
      .catch((err) => {
        if (err.name !== "CanceledError" && !controller.signal.aborted) {
          setResults([]);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false);
        }
      });

    return () => controller.abort();
  }, [debouncedKeyword]);

  const reset = useCallback(() => {
    setKeyword("");
    setDebouncedKeyword("");
    setResults([]);
  }, []);

  return { keyword, setKeyword, results, isLoading, reset };
}
