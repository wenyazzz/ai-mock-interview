import type { components } from "@/shared/contracts/generated/api";
type Schemas = components["schemas"];
export type Position = Schemas["PositionOutput"];

export type JobTarget = Omit<Schemas["JobOutput"], "parsed"> & {
  parsed: Required<Schemas["ParsedJob"]>;
};

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type ListPositionsParams = {
  category?: string | null;
  q?: string | null;
  include_disabled?: boolean;
  cursor?: string | null;
  limit?: number;
};
export type ListPositionsResult = components["schemas"]["PositionList"];
export type CreatePositionInput = {
  category: "前端" | "后端" | "Agent" | "算法" | "具身智能" | "其他";
  name: string;
  description?: string;
  skills?: Array<string>;
  default_jd?: string;
  enabled?: boolean;
};
export type CreatePositionResult = components["schemas"]["PositionOutput"];
export type UpdatePositionInput = {
  category?: "前端" | "后端" | "Agent" | "算法" | "具身智能" | "其他" | null;
  name?: string | null;
  description?: string | null;
  skills?: Array<string> | null;
  default_jd?: string | null;
  enabled?: boolean | null;
};
export type UpdatePositionResult = components["schemas"]["PositionOutput"];
export type DisablePositionResult = components["schemas"]["SuccessOutput"];
export type CreateJobTargetInput = {
  position_id?: string | null;
  jd_text?: string;
  company?: string;
  title?: string | null;
  skills?: Array<string> | null;
  assessment_summary?: string | null;
};
export type CreateJobTargetResult = JobTarget;
export type UpdateJobTargetInput = {
  title?: string | null;
  company?: string | null;
  parsed?: {
    skills?: Array<string> | null;
    assessment_summary?: string | null;
  } | null;
};
export type UpdateJobTargetResult = JobTarget;
