import { apiClient } from "./client";
import type {
  Skill,
  QuerySkillsParams,
  CreateSkillRequest,
  UpdateSkillRequest,
  EnabledSkill,
} from "@/types/skill";

interface PaginatedSkills {
  items: Skill[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
}

export const skillsApi = {
  /** 获取技能列表 */
  list: (params?: QuerySkillsParams) =>
    apiClient
      .get<PaginatedSkills>("/skills", { params })
      .then((res) => res.data),

  /** 获取单个技能详情 */
  get: (id: string) =>
    apiClient
      .get<Skill>(`/skills/${id}`)
      .then((res) => res.data),

  /** 创建技能 */
  create: (data: CreateSkillRequest) =>
    apiClient
      .post<Skill>("/skills", data)
      .then((res) => res.data),

  /** 更新技能 */
  update: (id: string, data: UpdateSkillRequest) =>
    apiClient
      .patch<Skill>(`/skills/${id}`, data)
      .then((res) => res.data),

  /** 删除技能 */
  delete: (id: string) =>
    apiClient
      .delete<{ success: boolean }>(`/skills/${id}`)
      .then((res) => res.data),

  /** 获取用户已启用的技能 */
  getEnabled: () =>
    apiClient
      .get<EnabledSkill[]>("/skills/enabled")
      .then((res) => res.data),

  /** 启用/禁用技能 */
  toggleEnabled: (skillId: string, enabled: boolean) =>
    apiClient
      .post<EnabledSkill>(`/skills/${skillId}/toggle`, { enabled })
      .then((res) => res.data),
};
