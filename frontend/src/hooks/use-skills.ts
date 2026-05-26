"use client";

import {
  useQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { skillsApi } from "@/lib/api/skills";
import type {
  QuerySkillsParams,
  CreateSkillRequest,
  UpdateSkillRequest,
} from "@/types/skill";

const KEYS = {
  skills: ["skills"] as const,
  skill: (id: string) => ["skills", id] as const,
  enabled: ["skills", "enabled"] as const,
};

export function useSkills(params: QuerySkillsParams = {}) {
  return useQuery({
    queryKey: [...KEYS.skills, params],
    queryFn: () => skillsApi.list(params),
  });
}

export function useSkill(id: string | undefined) {
  return useQuery({
    queryKey: KEYS.skill(id!),
    queryFn: () => skillsApi.get(id!),
    enabled: !!id,
  });
}

export function useCreateSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CreateSkillRequest) => skillsApi.create(data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.skills }),
  });
}

export function useUpdateSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateSkillRequest }) =>
      skillsApi.update(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: KEYS.skills });
      qc.invalidateQueries({ queryKey: KEYS.skill(id) });
    },
  });
}

export function useDeleteSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => skillsApi.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.skills }),
  });
}

export function useEnabledSkills() {
  return useQuery({
    queryKey: KEYS.enabled,
    queryFn: () => skillsApi.getEnabled(),
  });
}

export function useToggleSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ skillId, enabled }: { skillId: string; enabled: boolean }) =>
      skillsApi.toggleEnabled(skillId, enabled),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: KEYS.enabled });
      qc.invalidateQueries({ queryKey: KEYS.skills });
    },
  });
}
