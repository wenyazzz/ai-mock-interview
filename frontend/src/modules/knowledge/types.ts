import type { components } from "@/shared/contracts/generated/api";
export type KnowledgeBase = {
  id: string;
  name: string;
  description: string;
  role: string;
  document_count: number;
  question_count: number;
  active_question_count: number;
  created_at: string;
  updated_at: string;
};

export type Items<T> = { items: T[]; total: number };
export type KnowledgeDocument = {
  id: string;
  knowledge_base_id: string;
  title: string;
  file_name: string;
  source_url: string;
  source_version: string;
  license: string;
  content_hash: string;
  status: string;
  chunk_count: number;
  created_at: string;
};
export type DocumentDetail = KnowledgeDocument & {
  content: string;
  chunks: { id: string; position: number; content: string }[];
};
export type SearchHit = {
  chunk_id: string;
  document_id: string;
  title: string;
  text: string;
  source_url: string;
  source_version: string;
  license: string;
  score: number;
};
export type SearchResult = Items<SearchHit> & { search_mode: string };
export type KnowledgeAnswer = {
  answer: string;
  citations: SearchHit[];
  has_evidence: boolean;
};
export type Difficulty = "junior" | "mid" | "senior";
export type QuestionType = "knowledge" | "scenario";
export type QuestionStatus = "draft" | "active" | "archived";
export type QuestionFields = {
  question: string;
  question_type: QuestionType;
  reference_answer: string;
  key_points: string[];
  scoring_rubric: string[];
  follow_ups: string[];
  difficulty: Difficulty;
  status: QuestionStatus;
  source_refs: { chunk_id: string; quote: string }[];
};
export type KnowledgeQuestion = QuestionFields & {
  id: string;
  knowledge_base_id: string;
  version: number;
  created_at: string;
  updated_at: string;
};
export type Generation = {
  id: string;
  knowledge_base_id: string;
  status: "pending" | "running" | "succeeded" | "failed";
  requested_count: number;
  generated_count: number;
  error: string | null;
  version: number;
  created_at: string;
};

export const roleLabels: Record<string, string> = {
  backend: "后端开发",
  agent: "Agent 开发",
  frontend: "前端开发",
  algorithm: "算法",
  embodied: "具身智能",
  general: "通用知识",
};
export const statusLabels: Record<QuestionStatus, string> = {
  draft: "草稿",
  active: "已启用",
  archived: "已归档",
};

export const questionTypeLabels: Record<QuestionType, string> = {
  knowledge: "概念题",
  scenario: "场景题",
};

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type ListKnowledgeBasesParams = { limit?: number; offset?: number };
export type ListKnowledgeBasesResult = components["schemas"]["BaseList"];
export type CreateKnowledgeBaseInput = {
  name: string;
  description?: string;
  role?:
    "backend" | "agent" | "frontend" | "algorithm" | "embodied" | "general";
};
export type CreateKnowledgeBaseResult = components["schemas"]["BaseOutput"];
export type ImportBuiltinKnowledgeResult = components["schemas"]["BaseList"];
export type GetKnowledgeBaseResult = components["schemas"]["BaseOutput"];
export type UpdateKnowledgeBaseInput = {
  name?: string | null;
  description?: string | null;
  role?:
    | "backend"
    | "agent"
    | "frontend"
    | "algorithm"
    | "embodied"
    | "general"
    | null;
};
export type UpdateKnowledgeBaseResult = components["schemas"]["BaseOutput"];
export type DeleteKnowledgeBaseResult = void;
export type ListDocumentsParams = { limit?: number; offset?: number };
export type ListDocumentsResult = components["schemas"]["DocumentList"];
export type UploadDocumentResult = components["schemas"]["DocumentOutput"];
export type AddDocumentTextInput = {
  title: string;
  content: string;
  source_url?: string;
  source_version?: string;
  license?: string;
};
export type AddDocumentTextResult = components["schemas"]["DocumentOutput"];
export type GetDocumentResult = components["schemas"]["DocumentDetail"];
export type DeleteDocumentResult = void;
export type SearchKnowledgeInput = { query: string; limit?: number };
export type SearchKnowledgeResult = components["schemas"]["SearchOutput"];
export type AskKnowledgeInput = { question: string };
export type AskKnowledgeResult = components["schemas"]["AskOutput"];
export type ListQuestionsParams = {
  q?: string;
  status?: "draft" | "active" | "archived" | null;
  difficulty?: "junior" | "mid" | "senior" | null;
  question_type?: "knowledge" | "scenario" | null;
  limit?: number;
  offset?: number;
};
export type ListQuestionsResult = components["schemas"]["QuestionList"];
export type CreateQuestionInput = {
  question: string;
  question_type?: "knowledge" | "scenario";
  reference_answer?: string;
  key_points?: Array<string>;
  scoring_rubric?: Array<string>;
  follow_ups?: Array<string>;
  source_refs?: Array<{ chunk_id: string; quote: string }>;
  difficulty?: "junior" | "mid" | "senior";
  status?: "draft" | "active" | "archived";
};
export type CreateQuestionResult = components["schemas"]["QuestionOutput"];
export type UpdateQuestionInput = {
  question?: string | null;
  question_type?: "knowledge" | "scenario" | null;
  reference_answer?: string | null;
  key_points?: Array<string> | null;
  scoring_rubric?: Array<string> | null;
  follow_ups?: Array<string> | null;
  source_refs?: Array<{ chunk_id: string; quote: string }> | null;
  difficulty?: "junior" | "mid" | "senior" | null;
  status?: "draft" | "active" | "archived" | null;
  version?: number | null;
};
export type UpdateQuestionResult = components["schemas"]["QuestionOutput"];
export type DeleteQuestionResult = void;
export type StartGenerationInput = {
  question_type?: "knowledge" | "scenario";
  count?: number;
  difficulty?: "junior" | "mid" | "senior";
  topic?: string;
};
export type StartGenerationResult = components["schemas"]["GenerationOutput"];
export type ListGenerationsParams = { limit?: number };
export type ListGenerationsResult = components["schemas"]["GenerationList"];
export type GetGenerationResult = components["schemas"]["GenerationOutput"];
export type RetryGenerationResult = components["schemas"]["GenerationOutput"];

export const difficultyLabels: Record<string, string> = {
  junior: "基础",
  mid: "进阶",
  senior: "挑战",
};

export type UploadDocumentInput = {
  file: File;
  title: string;
  source_url: string;
  source_version: string;
  license: string;
};
