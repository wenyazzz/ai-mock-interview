import { request, type RequestOptions } from "@/shared/request";
import type * as T from "./types";

/** GET /api/v1/health */
export function getHealth(
  options: RequestOptions = {},
): Promise<T.GetHealthResult> {
  return request<T.GetHealthResult>(`/health`, { ...options, method: "GET" });
}
