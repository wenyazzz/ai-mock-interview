import { request, withQuery, type RequestOptions } from "@/shared/request";
import type * as T from "./types";

/** GET /api/v1/positions */
export function listPositions(
  params: T.ListPositionsParams = {},
  options: RequestOptions = {},
): Promise<T.ListPositionsResult> {
  return request<T.ListPositionsResult>(withQuery(`/positions`, params), {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/positions */
export function createPosition(
  input: T.CreatePositionInput,
  options: RequestOptions = {},
): Promise<T.CreatePositionResult> {
  return request<T.CreatePositionResult>(`/positions`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** PATCH /api/v1/positions/{position_id} */
export function updatePosition(
  position_id: string,
  input: T.UpdatePositionInput,
  options: RequestOptions = {},
): Promise<T.UpdatePositionResult> {
  return request<T.UpdatePositionResult>(
    `/positions/${encodeURIComponent(position_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}

/** DELETE /api/v1/positions/{position_id} */
export function disablePosition(
  position_id: string,
  options: RequestOptions = {},
): Promise<T.DisablePositionResult> {
  return request<T.DisablePositionResult>(
    `/positions/${encodeURIComponent(position_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** POST /api/v1/job-targets */
export function createJobTarget(
  input: T.CreateJobTargetInput,
  options: RequestOptions = {},
): Promise<T.CreateJobTargetResult> {
  return request<T.CreateJobTargetResult>(`/job-targets`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** PATCH /api/v1/job-targets/{target_id} */
export function updateJobTarget(
  target_id: string,
  input: T.UpdateJobTargetInput,
  options: RequestOptions = {},
): Promise<T.UpdateJobTargetResult> {
  return request<T.UpdateJobTargetResult>(
    `/job-targets/${encodeURIComponent(target_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}
