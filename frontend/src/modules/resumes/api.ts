import {
  request,
  requestBlob,
  withQuery,
  type RequestOptions,
} from "@/shared/request";
import type * as T from "./types";

/** POST /api/v1/resumes */
export function uploadResume(
  file: File,
  options: RequestOptions = {},
): Promise<T.UploadResumeResult> {
  return request<T.UploadResumeResult>(`/resumes`, {
    ...options,
    method: "POST",
    body: (() => {
      const data = new FormData();
      data.append("file", file);
      return data;
    })(),
  });
}

/** GET /api/v1/resumes */
export function listResumes(
  params: T.ListResumesParams = {},
  options: RequestOptions = {},
): Promise<T.ListResumesResult> {
  return request<T.ListResumesResult>(withQuery(`/resumes`, params), {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/resumes/{resume_id}/retry */
export function retryResume(
  resume_id: string,
  input: T.RetryResumeInput,
  options: RequestOptions = {},
): Promise<T.RetryResumeResult> {
  return request<T.RetryResumeResult>(
    `/resumes/${encodeURIComponent(resume_id)}/retry`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/resumes/{resume_id} */
export function getResume(
  resume_id: string,
  options: RequestOptions = {},
): Promise<T.GetResumeResult> {
  return request<T.GetResumeResult>(
    `/resumes/${encodeURIComponent(resume_id)}`,
    { ...options, method: "GET" },
  );
}

/** PATCH /api/v1/resumes/{resume_id} */
export function updateResume(
  resume_id: string,
  input: T.UpdateResumeInput,
  options: RequestOptions = {},
): Promise<T.UpdateResumeResult> {
  return request<T.UpdateResumeResult>(
    `/resumes/${encodeURIComponent(resume_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}

/** DELETE /api/v1/resumes/{resume_id} */
export function deleteResume(
  resume_id: string,
  options: RequestOptions = {},
): Promise<T.DeleteResumeResult> {
  return request<T.DeleteResumeResult>(
    `/resumes/${encodeURIComponent(resume_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** GET /api/v1/resumes/{resume_id}/file */
export function downloadResume(
  resume_id: string,
  options: RequestOptions = {},
): Promise<T.DownloadResumeResult> {
  return requestBlob(`/resumes/${encodeURIComponent(resume_id)}/file`, {
    ...options,
    method: "GET",
  });
}

export function resumeFileUrl(resumeId: string): string {
  return `/api/v1/resumes/${encodeURIComponent(resumeId)}/file`;
}
