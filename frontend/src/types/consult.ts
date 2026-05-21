// ==================== TOC / Outline Types ====================

export interface TocNode {
  title: string;
  level: string;
  id: string;
  assignee: string;
  content?: string;
  sort_order?: number;
  subheadings: TocNode[];
}

export interface NormalizedToc {
  article_title: string;
  catalog: TocNode[];
}

// ==================== Wizard Step Types ====================

export interface ArticleTypeOption {
  label: string;
  value: string;
  disabled?: boolean;
}

export interface KeywordItem {
  id: string;
  value: string;
  editing: boolean;
}

export interface RefItemData {
  id: string;
  title: string;
  type: 'trans' | 'kb' | 'local' | 'web';
  ext: string;
  url?: string;
  engine?: string;
}

export interface FavItem {
  id: string;
  title: string;
  url: string;
  engine?: string;
}

export interface Step1Data {
  type: string;
  title: string;
  cardType: string | null;
}

export interface Step2Data {
  keywords: string[];
  detail: string;
}

export interface Step3Data {
  selectedFiles: RefItemData[];
}

export interface Step4Data {
  toc: NormalizedToc | null;
}

export interface ConsultStepsData {
  step1: Step1Data;
  step2: Step2Data;
  step3: Step3Data;
  step4: Step4Data;
}

// ==================== Generation Progress ====================

export interface GenerationProgress {
  completed: number;
  total: number;
  currentTitle: string;
}

// ==================== Outline Record (Recent Activity) ====================

export interface OutlineRecord {
  outline_id?: string | number;
  id?: string | number;
  section_id?: string | number;
  project_id?: string | number;
  dify_dataset_id?: string | number;
  article_title?: string;
  title?: string;
  section_title?: string;
  created_by?: string;
  createdBy?: string;
  author?: string;
  updated_at?: string;
  update_time?: string;
  updatedAt?: string;
  dataset_id?: string;
  datasetId?: string;
  key?: React.Key;
}

// ==================== Web Search Types ====================

export interface WebSearchResult {
  title?: string;
  url?: string;
  engines?: string[];
  engine?: string;
  body?: string;
  score?: number;
}

// ==================== Slate Editor ====================

declare module 'slate' {
  interface CustomTypes {
    Element: {
      type: string;
      align?: 'left' | 'center' | 'right' | 'justify';
      textIndent?: string;
      lineHeight?: string;
      children: import('slate').Descendant[];
    };
  }
}
