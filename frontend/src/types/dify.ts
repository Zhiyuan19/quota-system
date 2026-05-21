export interface DifyDataset {
  id: string;
  name: string;
  description: string;
  provider: string;
  permission: string;
  data_source_type: string;
  indexing_technique: string;
  app_count: number;
  document_count: number;
  word_count: number;
  author_name?: string;
  created_by: string;
  created_at: number;
  updated_by: string;
  updated_at: number;
  embedding_model: string;
  embedding_model_provider: string;
  embedding_available: boolean;
  summary_index_setting?: {
    enable: boolean;
    model_name: string;
    model_provider_name: string;
    summary_prompt: string;
  };
}

export interface QueryDifyDatasetsParams {
  page?: number;
  limit?: number;
}

export interface DifyPaginatedResponse<T> {
  data: T[];
  total: number;
  page: number;
  limit: number;
  has_more: boolean;
}

export interface DifyDocument {
  id: string;
  position: number;
  data_source_type: string;
  data_source_info: Record<string, unknown>;
  dataset_process_rule_id: string;
  name: string;
  created_from: string;
  created_by: string;
  created_at: number;
  tokens: number;
  indexing_status: string;
  error: string;
  enabled: boolean;
  disabled_at: number;
  disabled_by: string;
  archived: boolean;
  display_status: "available" | "queuing" | "indexing" | "error";
  word_count: number;
  hit_count: number;
  doc_form: string;
}

export interface QueryDifyDocumentsParams {
  page?: number;
  limit?: number;
}
