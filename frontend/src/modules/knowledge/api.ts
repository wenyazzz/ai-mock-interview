import { request, withQuery, type RequestOptions } from "@/shared/request";
import type * as T from "./types";

/** GET /api/v1/knowledge-bases */
export function listKnowledgeBases(
  params: T.ListKnowledgeBasesParams = {},
  options: RequestOptions = {},
): Promise<T.ListKnowledgeBasesResult> {
  return request<T.ListKnowledgeBasesResult>(
    withQuery(`/knowledge-bases`, params),
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/knowledge-bases */
export function createKnowledgeBase(
  input: T.CreateKnowledgeBaseInput,
  options: RequestOptions = {},
): Promise<T.CreateKnowledgeBaseResult> {
  return request<T.CreateKnowledgeBaseResult>(`/knowledge-bases`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** POST /api/v1/knowledge-bases/import-builtin */
export function importBuiltinKnowledge(
  options: RequestOptions = {},
): Promise<T.ImportBuiltinKnowledgeResult> {
  return request<T.ImportBuiltinKnowledgeResult>(
    `/knowledge-bases/import-builtin`,
    { ...options, method: "POST" },
  );
}

/** GET /api/v1/knowledge-bases/{base_id} */
export function getKnowledgeBase(
  base_id: string,
  options: RequestOptions = {},
): Promise<T.GetKnowledgeBaseResult> {
  return request<T.GetKnowledgeBaseResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}`,
    { ...options, method: "GET" },
  );
}

/** PATCH /api/v1/knowledge-bases/{base_id} */
export function updateKnowledgeBase(
  base_id: string,
  input: T.UpdateKnowledgeBaseInput,
  options: RequestOptions = {},
): Promise<T.UpdateKnowledgeBaseResult> {
  return request<T.UpdateKnowledgeBaseResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}

/** DELETE /api/v1/knowledge-bases/{base_id} */
export function deleteKnowledgeBase(
  base_id: string,
  options: RequestOptions = {},
): Promise<T.DeleteKnowledgeBaseResult> {
  return request<T.DeleteKnowledgeBaseResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** GET /api/v1/knowledge-bases/{base_id}/documents */
export function listDocuments(
  base_id: string,
  params: T.ListDocumentsParams = {},
  options: RequestOptions = {},
): Promise<T.ListDocumentsResult> {
  return request<T.ListDocumentsResult>(
    withQuery(
      `/knowledge-bases/${encodeURIComponent(base_id)}/documents`,
      params,
    ),
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/documents */
export function uploadDocument(
  base_id: string,
  input: T.UploadDocumentInput,
  options: RequestOptions = {},
): Promise<T.UploadDocumentResult> {
  const body = new FormData();
  body.append("file", input.file);
  for (const key of [
    "title",
    "source_url",
    "source_version",
    "license",
  ] as const)
    body.append(key, input[key]);
  return request<T.UploadDocumentResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/documents`,
    { ...options, method: "POST", body },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/texts */
export function addDocumentText(
  base_id: string,
  input: T.AddDocumentTextInput,
  options: RequestOptions = {},
): Promise<T.AddDocumentTextResult> {
  return request<T.AddDocumentTextResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/texts`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/knowledge-documents/{document_id} */
export function getDocument(
  document_id: string,
  options: RequestOptions = {},
): Promise<T.GetDocumentResult> {
  return request<T.GetDocumentResult>(
    `/knowledge-documents/${encodeURIComponent(document_id)}`,
    { ...options, method: "GET" },
  );
}

/** DELETE /api/v1/knowledge-documents/{document_id} */
export function deleteDocument(
  document_id: string,
  options: RequestOptions = {},
): Promise<T.DeleteDocumentResult> {
  return request<T.DeleteDocumentResult>(
    `/knowledge-documents/${encodeURIComponent(document_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/search */
export function searchKnowledge(
  base_id: string,
  input: T.SearchKnowledgeInput,
  options: RequestOptions = {},
): Promise<T.SearchKnowledgeResult> {
  return request<T.SearchKnowledgeResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/search`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/ask */
export function askKnowledge(
  base_id: string,
  input: T.AskKnowledgeInput,
  options: RequestOptions = {},
): Promise<T.AskKnowledgeResult> {
  return request<T.AskKnowledgeResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/ask`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/knowledge-bases/{base_id}/questions */
export function listQuestions(
  base_id: string,
  params: T.ListQuestionsParams = {},
  options: RequestOptions = {},
): Promise<T.ListQuestionsResult> {
  return request<T.ListQuestionsResult>(
    withQuery(
      `/knowledge-bases/${encodeURIComponent(base_id)}/questions`,
      params,
    ),
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/questions */
export function createQuestion(
  base_id: string,
  input: T.CreateQuestionInput,
  options: RequestOptions = {},
): Promise<T.CreateQuestionResult> {
  return request<T.CreateQuestionResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/questions`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** PATCH /api/v1/questions/{question_id} */
export function updateQuestion(
  question_id: string,
  input: T.UpdateQuestionInput,
  options: RequestOptions = {},
): Promise<T.UpdateQuestionResult> {
  return request<T.UpdateQuestionResult>(
    `/questions/${encodeURIComponent(question_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}

/** DELETE /api/v1/questions/{question_id} */
export function deleteQuestion(
  question_id: string,
  options: RequestOptions = {},
): Promise<T.DeleteQuestionResult> {
  return request<T.DeleteQuestionResult>(
    `/questions/${encodeURIComponent(question_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** POST /api/v1/knowledge-bases/{base_id}/generate */
export function startGeneration(
  base_id: string,
  input: T.StartGenerationInput,
  options: RequestOptions = {},
): Promise<T.StartGenerationResult> {
  return request<T.StartGenerationResult>(
    `/knowledge-bases/${encodeURIComponent(base_id)}/generate`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/knowledge-bases/{base_id}/generations */
export function listGenerations(
  base_id: string,
  params: T.ListGenerationsParams = {},
  options: RequestOptions = {},
): Promise<T.ListGenerationsResult> {
  return request<T.ListGenerationsResult>(
    withQuery(
      `/knowledge-bases/${encodeURIComponent(base_id)}/generations`,
      params,
    ),
    { ...options, method: "GET" },
  );
}

/** GET /api/v1/knowledge-generations/{generation_id} */
export function getGeneration(
  generation_id: string,
  options: RequestOptions = {},
): Promise<T.GetGenerationResult> {
  return request<T.GetGenerationResult>(
    `/knowledge-generations/${encodeURIComponent(generation_id)}`,
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/knowledge-generations/{generation_id}/retry */
export function retryGeneration(
  generation_id: string,
  options: RequestOptions = {},
): Promise<T.RetryGenerationResult> {
  return request<T.RetryGenerationResult>(
    `/knowledge-generations/${encodeURIComponent(generation_id)}/retry`,
    { ...options, method: "POST" },
  );
}
