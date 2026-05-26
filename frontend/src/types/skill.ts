export interface Skill {
  id: string;
  name: string;
  description: string;
  category: string;
  instruction: string;
  toolDefinition: ToolDefinition | null;
  handlerType: SkillHandlerType;
  handlerConfig: Record<string, unknown> | null;
  icon: string | null;
  isPublic: boolean;
  creatorId: string | null;
  creator: { id: string; nickname: string } | null;
  createdAt: string;
  updatedAt: string;
}

export interface ToolDefinition {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export type SkillHandlerType =
  | "knowledge_search"
  | "web_search"
  | "instruction_only"
  | "custom_api";

export interface EnabledSkill {
  id: string;
  skillId: string;
  skill: Skill;
  enabled: boolean;
}

export interface QuerySkillsParams {
  page?: number;
  pageSize?: number;
  category?: string;
  keyword?: string;
  scope?: "community" | "mine";
  sortBy?: "popular" | "latest";
}

export interface CreateSkillRequest {
  name: string;
  description: string;
  category: string;
  instruction: string;
  toolDefinition?: ToolDefinition | null;
  handlerType: SkillHandlerType;
  handlerConfig?: Record<string, unknown> | null;
  icon?: string;
  isPublic: boolean;
}

export interface UpdateSkillRequest {
  name?: string;
  description?: string;
  category?: string;
  instruction?: string;
  toolDefinition?: ToolDefinition | null;
  handlerType?: SkillHandlerType;
  handlerConfig?: Record<string, unknown> | null;
  icon?: string;
  isPublic?: boolean;
}
