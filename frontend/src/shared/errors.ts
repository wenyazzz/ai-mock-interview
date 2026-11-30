export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | undefined;
  readonly details: Record<string, unknown> | undefined;
  constructor(
    status: number,
    error: {
      code?: string;
      message?: string;
      request_id?: string;
      details?: Record<string, unknown>;
    },
  ) {
    super(error.message || "请求未完成，请稍后重试");
    this.name = "ApiError";
    this.status = status;
    this.code = error.code || "UNKNOWN";
    this.requestId = error.request_id;
    this.details = error.details;
  }
}
