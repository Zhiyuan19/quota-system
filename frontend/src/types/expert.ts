export interface Expert {
  id: string;
  name: string;
  avatar?: string | null;
  description: string;
  systemPrompt: string;
  category: string;
  isPublic: boolean;
  creatorId?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ExpertWithCreator extends Expert {
  creator?: {
    id: string;
    nickname: string;
  } | null;
  viewCount: number;
}

export interface QueryExpertsParams {
  page?: number;
  pageSize?: number;
  category?: string;
  keyword?: string;
  scope?: "community" | "mine";
  sortBy?: "popular" | "latest";
}

export interface CreateExpertRequest {
  name: string;
  avatar?: string;
  description: string;
  systemPrompt: string;
  category: string;
  isPublic?: boolean;
}

export interface UpdateExpertRequest {
  name?: string;
  avatar?: string;
  description?: string;
  systemPrompt?: string;
  category?: string;
  isPublic?: boolean;
}
