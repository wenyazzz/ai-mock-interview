import { ApiError } from "./errors";
import { setSessionStatus } from "./stores/session";

let refreshing: Promise<boolean> | null = null;
async function rotateSession(): Promise<boolean> {
  if (refreshing) return refreshing;
  const work = async () => {
    const probe = await fetch("/api/v1/me", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (probe.ok) return true;
    const response = await fetch("/api/v1/auth/refresh", {
      method: "POST",
      credentials: "same-origin",
    });
    return response.ok;
  };
  const pending =
    typeof navigator !== "undefined" && navigator.locks
      ? navigator.locks.request("mock-interview-auth-refresh", work)
      : work();
  const result = Promise.resolve(pending)
    .then((value) => Boolean(value))
    .finally(() => {
      refreshing = null;
    });
  refreshing = result;
  return result;
}

export async function requestResponse(
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  const url = path.startsWith("/api/")
    ? path
    : `/api/v1${path.startsWith("/") ? "" : "/"}${path}`;
  const headers = new Headers(options.headers);
  if (typeof options.body === "string" && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json");
  const request = () =>
    fetch(url, {
      ...options,
      headers,
      credentials: "same-origin",
      cache: "no-store",
    });
  let response: Response;
  try {
    response = await request();
    if (
      response.status === 401 &&
      !/^\/api\/v1\/(auth|setup)(\/|$)/.test(url) &&
      (await rotateSession())
    )
      response = await request();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiError(0, {
      code: "NETWORK_ERROR",
      message: "暂时无法连接服务，请检查网络后重试",
    });
  }
  if (!response.ok) {
    if (
      response.status === 401 &&
      !/^\/api\/v1\/(auth|setup)(\/|$)/.test(url)
    ) {
      setSessionStatus("expired");
    }
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      response.status,
      body.error || { message: "请求未完成，请稍后重试" },
    );
  }
  return response;
}

export async function request<T = void>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await requestResponse(path, options);
  if (response.status === 204 || response.headers.get("content-length") === "0")
    return undefined as T;
  return response.json() as Promise<T>;
}
export async function requestBlob(
  path: string,
  options: RequestInit = {},
): Promise<Blob> {
  return (await requestResponse(path, options)).blob();
}
export type RequestOptions = Pick<RequestInit, "headers" | "signal">;

export function withQuery(path: string, values: object): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null) params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `${path}?${query}` : path;
}
