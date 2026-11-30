import {
  request,
  requestBlob,
  withQuery,
  type RequestOptions,
} from "@/shared/request";
import type * as T from "./types";

/** POST /api/v1/interviews */
export function createInterview(
  input: T.CreateInterviewInput,
  options: RequestOptions = {},
): Promise<T.CreateInterviewResult> {
  return request<T.CreateInterviewResult>(`/interviews`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/interviews */
export function listInterviews(
  params: T.ListInterviewsParams = {},
  options: RequestOptions = {},
): Promise<T.ListInterviewsResult> {
  return request<T.ListInterviewsResult>(withQuery(`/interviews`, params), {
    ...options,
    method: "GET",
  });
}

/** GET /api/v1/interviews/{iid} */
export function getInterview(
  iid: string,
  options: RequestOptions = {},
): Promise<T.GetInterviewResult> {
  return request<T.GetInterviewResult>(
    `/interviews/${encodeURIComponent(iid)}`,
    { ...options, method: "GET" },
  );
}

/** DELETE /api/v1/interviews/{iid} */
export function deleteInterview(
  iid: string,
  options: RequestOptions = {},
): Promise<T.DeleteInterviewResult> {
  return request<T.DeleteInterviewResult>(
    `/interviews/${encodeURIComponent(iid)}`,
    { ...options, method: "DELETE" },
  );
}

/** GET /api/v1/interviews/{iid}/transcript */
export function getTranscript(
  iid: string,
  options: RequestOptions = {},
): Promise<T.GetTranscriptResult> {
  return request<T.GetTranscriptResult>(
    `/interviews/${encodeURIComponent(iid)}/transcript`,
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/interviews/{iid}/cancel */
export function cancelInterview(
  iid: string,
  options: RequestOptions = {},
): Promise<T.CancelInterviewResult> {
  return request<T.CancelInterviewResult>(
    `/interviews/${encodeURIComponent(iid)}/cancel`,
    { ...options, method: "POST" },
  );
}

/** POST /api/v1/interviews/{iid}/end */
export function endInterview(
  iid: string,
  input: T.EndInterviewInput = {},
  options: RequestOptions = {},
): Promise<T.EndInterviewResult> {
  return request<T.EndInterviewResult>(
    `/interviews/${encodeURIComponent(iid)}/end`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/ws-ticket */
export function createInterviewTicket(
  iid: string,
  input: T.CreateInterviewTicketInput,
  options: RequestOptions = {},
): Promise<T.CreateInterviewTicketResult> {
  return request<T.CreateInterviewTicketResult>(
    `/interviews/${encodeURIComponent(iid)}/ws-ticket`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/resume */
export function resumeInterview(
  iid: string,
  input: T.ResumeInterviewInput,
  options: RequestOptions = {},
): Promise<T.ResumeInterviewResult> {
  return request<T.ResumeInterviewResult>(
    `/interviews/${encodeURIComponent(iid)}/resume`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** PUT /api/v1/interviews/{iid}/turns/{turn_id}/audio */
export function uploadAnswerAudio(
  iid: string,
  turn_id: string,
  input: Blob,
  options: RequestOptions = {},
): Promise<T.UploadAnswerAudioResult> {
  return request<T.UploadAnswerAudioResult>(
    `/interviews/${encodeURIComponent(iid)}/turns/${encodeURIComponent(turn_id)}/audio`,
    {
      ...options,
      method: "PUT",
      body: input,
      headers: { "Content-Type": input.type, ...options.headers },
    },
  );
}

/** GET /api/v1/interviews/{iid}/turns/{turn_id}/audio */
export function downloadAnswerAudio(
  iid: string,
  turn_id: string,
  options: RequestOptions = {},
): Promise<T.DownloadAnswerAudioResult> {
  return requestBlob(
    `/interviews/${encodeURIComponent(iid)}/turns/${encodeURIComponent(turn_id)}/audio`,
    { ...options, method: "GET" },
  );
}

/** GET /api/v1/interviews/{iid}/speech-settings */
export function getInterviewSpeechSettings(
  iid: string,
  options: RequestOptions = {},
): Promise<T.GetInterviewSpeechSettingsResult> {
  return request<T.GetInterviewSpeechSettingsResult>(
    `/interviews/${encodeURIComponent(iid)}/speech-settings`,
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/interviews/{iid}/turns/{turn_id}/revisions */
export function reviseAnswer(
  iid: string,
  turn_id: string,
  input: T.ReviseAnswerInput,
  options: RequestOptions = {},
): Promise<T.ReviseAnswerResult> {
  return request<T.ReviseAnswerResult>(
    `/interviews/${encodeURIComponent(iid)}/turns/${encodeURIComponent(turn_id)}/revisions`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/interviews/{iid}/turns/{turn_id}/revisions */
export function listAnswerRevisions(
  iid: string,
  turn_id: string,
  params: T.ListAnswerRevisionsParams = {},
  options: RequestOptions = {},
): Promise<T.ListAnswerRevisionsResult> {
  return request<T.ListAnswerRevisionsResult>(
    withQuery(
      `/interviews/${encodeURIComponent(iid)}/turns/${encodeURIComponent(turn_id)}/revisions`,
      params,
    ),
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/interviews/{iid}/answers/append */
export function appendAnswer(
  iid: string,
  input: T.AppendAnswerInput,
  options: RequestOptions = {},
): Promise<T.AppendAnswerResult> {
  return request<T.AppendAnswerResult>(
    `/interviews/${encodeURIComponent(iid)}/answers/append`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/tasks/{topic_id}/submissions */
export function submitTask(
  iid: string,
  topic_id: string,
  input: T.SubmitTaskInput,
  options: RequestOptions = {},
): Promise<T.SubmitTaskResult> {
  return request<T.SubmitTaskResult>(
    `/interviews/${encodeURIComponent(iid)}/tasks/${encodeURIComponent(topic_id)}/submissions`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/controls/{control_id}/resolve */
export function resolveControl(
  iid: string,
  control_id: string,
  input: T.ResolveControlInput,
  options: RequestOptions = {},
): Promise<T.ResolveControlResult> {
  return request<T.ResolveControlResult>(
    `/interviews/${encodeURIComponent(iid)}/controls/${encodeURIComponent(control_id)}/resolve`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/turn-completion */
export function checkTurnCompletion(
  iid: string,
  input: T.CheckTurnCompletionInput,
  options: RequestOptions = {},
): Promise<T.CheckTurnCompletionResult> {
  return request<T.CheckTurnCompletionResult>(
    `/interviews/${encodeURIComponent(iid)}/turn-completion`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/telemetry */
export function collectTelemetry(
  iid: string,
  input: T.CollectTelemetryInput,
  options: RequestOptions = {},
): Promise<T.CollectTelemetryResult> {
  return request<T.CollectTelemetryResult>(
    `/interviews/${encodeURIComponent(iid)}/telemetry`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** GET /api/v1/interviews/{iid}/telemetry/metrics */
export function getTelemetryMetrics(
  iid: string,
  options: RequestOptions = {},
): Promise<T.GetTelemetryMetricsResult> {
  return request<T.GetTelemetryMetricsResult>(
    `/interviews/${encodeURIComponent(iid)}/telemetry/metrics`,
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/interviews/{iid}/speech-ticket */
export function createSpeechTicket(
  iid: string,
  input: T.CreateSpeechTicketInput,
  options: RequestOptions = {},
): Promise<T.CreateSpeechTicketResult> {
  return request<T.CreateSpeechTicketResult>(
    `/interviews/${encodeURIComponent(iid)}/speech-ticket`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}
