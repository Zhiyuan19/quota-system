"use client";

import { useQuery, useMutation } from "@tanstack/react-query";
import type { OutlineRecord } from "@/types/consult";
import {
  call_model,
  fetchNormalUserUsernames,
  get_user_memberships,
  get_project_members,
  get_project_assignee_sections,
  search_project_knowledge,
  generate_table_of_content,
  save_document_outline,
  get_document_outline,
  update_document_section,
  delete_document_section,
  extract_keywords,
  list_uploaded_files,
  uploads_recording,
  searchEngineQuery,
  getUserFavorites,
} from "@/lib/api/consult";

// ==================== Recent Records ====================

export function useConsultRecentRecords(
  username: string | undefined,
  page: number = 1,
  pageSize: number = 10
) {
  return useQuery({
    queryKey: ["consult", "recent-records", username, page, pageSize],
    queryFn: async (): Promise<{
      data: OutlineRecord[];
      total: number;
    }> => {
      if (!username) return { data: [], total: 0 };
      const membershipsRes = await get_user_memberships(username);
      const memberships = Array.isArray(
        (membershipsRes as Record<string, unknown>).memberships
      )
        ? ((membershipsRes as Record<string, unknown>).memberships as Array<
            Record<string, unknown>
          >)
        : [];
      const projectIds = memberships
        .map((m) => m.project_id as string | number | undefined)
        .filter(
          (id): id is string | number =>
            id !== undefined && id !== null
        );
      if (projectIds.length === 0) return { data: [], total: 0 };
      const sectionsRes = await get_project_assignee_sections(
        projectIds,
        username,
        page,
        pageSize
      );
      const data = sectionsRes as Record<string, unknown>;
      return {
        data: (Array.isArray(data.items)
          ? data.items
          : Array.isArray(data.sections)
            ? data.sections
            : []) as OutlineRecord[],
        total: (data.total_items ?? data.total ?? 0) as number,
      };
    },
    enabled: !!username,
  });
}

// ==================== Project Members ====================

export function useProjectMembers(projectId: string | number | undefined) {
  return useQuery({
    queryKey: ["consult", "project-members", projectId],
    queryFn: () =>
      projectId ? get_project_members(projectId) : Promise.resolve(null),
    enabled: !!projectId,
  });
}

// ==================== Web Favorites ====================

export function useUserFavorites(username: string | undefined) {
  return useQuery({
    queryKey: ["consult", "favorites", username],
    queryFn: () =>
      username ? getUserFavorites(username) : Promise.resolve(null),
    enabled: !!username,
  });
}

// ==================== Uploaded Files ====================

export function useListUploadedFiles(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: ["consult", "files", params],
    queryFn: () => list_uploaded_files(params),
  });
}

// ==================== Document Outline ====================

export function useDocumentOutline(outlineId: string | number | undefined) {
  return useQuery({
    queryKey: ["consult", "outline", outlineId],
    queryFn: () =>
      outlineId
        ? get_document_outline(outlineId)
        : Promise.resolve(null),
    enabled: !!outlineId,
  });
}

// ==================== Knowledge Base Search ====================

export function useSearchKnowledge(
  projectId: string | number | undefined,
  query: string,
  datasetId: string | undefined
) {
  return useQuery({
    queryKey: ["consult", "search-knowledge", projectId, query, datasetId],
    queryFn: () =>
      projectId && datasetId && query
        ? search_project_knowledge(projectId, query, datasetId)
        : Promise.resolve(null),
    enabled: !!(projectId && datasetId && query?.trim()),
  });
}

// ==================== Mutations ====================

export function useCallModel() {
  return useMutation({
    mutationFn: (params: {
      question: string;
      max_tokens?: number;
      timeout?: number;
    }) =>
      call_model(params.question, params.max_tokens, params.timeout),
  });
}

export function useGenerateToc() {
  return useMutation({
    mutationFn: (params: {
      title: string;
      keywords?: string;
      details?: string;
      file_ids?: Array<number | string>;
      urls?: string[];
    }) => generate_table_of_content(params),
  });
}

export function useExtractKeywords() {
  return useMutation({
    mutationFn: (text_content: string) => extract_keywords(text_content),
  });
}

export function useSaveOutline() {
  return useMutation({
    mutationFn: (params: {
      payload: Record<string, unknown>;
      options: { projectId?: number; userId?: string; createdBy?: string };
    }) => save_document_outline(params.payload, params.options),
  });
}

export function useUpdateSection() {
  return useMutation({
    mutationFn: (params: {
      sectionId: string | number;
      content: string;
      expectedUpdatedAt?: string;
    }) =>
      update_document_section(
        params.sectionId,
        params.content,
        params.expectedUpdatedAt
      ),
  });
}

export function useDeleteSection() {
  return useMutation({
    mutationFn: (sectionId: string | number) =>
      delete_document_section(sectionId),
  });
}

export function useSearchEngine() {
  return useMutation({
    mutationFn: (params: {
      q: string;
      pageno?: number;
      categories?: string;
      format?: "json" | "html";
    }) =>
      searchEngineQuery(
        params.q,
        params.pageno,
        params.categories,
        params.format
      ),
  });
}

export function useUploadFile() {
  return useMutation({
    mutationFn: (params: { file: File; user: string }) =>
      uploads_recording(params.file, params.user),
  });
}

export function useNormalUserUsernames() {
  return useQuery({
    queryKey: ["consult", "normal-user-usernames"],
    queryFn: fetchNormalUserUsernames,
  });
}
