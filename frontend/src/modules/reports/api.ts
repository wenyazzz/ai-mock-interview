import { request, withQuery, type RequestOptions } from "@/shared/request";
import type * as T from "./types";

/** GET /api/v1/interviews/{iid}/report */
export function getReport(
  iid: string,
  options: RequestOptions = {},
): Promise<T.GetReportResult> {
  return request<T.GetReportResult>(
    `/interviews/${encodeURIComponent(iid)}/report`,
    { ...options, method: "GET" },
  );
}

/** POST /api/v1/interviews/{iid}/report/retry */
export function retryReport(
  iid: string,
  input: T.RetryReportInput,
  options: RequestOptions = {},
): Promise<T.RetryReportResult> {
  return request<T.RetryReportResult>(
    `/interviews/${encodeURIComponent(iid)}/report/retry`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/interviews/{iid}/report/reevaluate */
export function reevaluateReport(
  iid: string,
  input: T.ReevaluateReportInput,
  options: RequestOptions = {},
): Promise<T.ReevaluateReportResult> {
  return request<T.ReevaluateReportResult>(
    `/interviews/${encodeURIComponent(iid)}/report/reevaluate`,
    { ...options, method: "POST", body: JSON.stringify(input) },
  );
}

/** POST /api/v1/feedback */
export function createFeedback(
  input: T.CreateFeedbackInput,
  options: RequestOptions = {},
): Promise<T.CreateFeedbackResult> {
  return request<T.CreateFeedbackResult>(`/feedback`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/stats/trend */
export function getTrend(
  options: RequestOptions = {},
): Promise<T.GetTrendResult> {
  return request<T.GetTrendResult>(`/stats/trend`, {
    ...options,
    method: "GET",
  });
}

/** GET /api/v1/interviews/{iid}/report/snapshots */
export function listReportSnapshots(
  iid: string,
  params: T.ListReportSnapshotsParams = {},
  options: RequestOptions = {},
): Promise<T.ListReportSnapshotsResult> {
  return request<T.ListReportSnapshotsResult>(
    withQuery(
      `/interviews/${encodeURIComponent(iid)}/report/snapshots`,
      params,
    ),
    { ...options, method: "GET" },
  );
}
