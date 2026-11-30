import type { components } from "@/shared/contracts/generated/api";
type Schemas = components["schemas"];
export type ReportScope = "full" | "partial" | "brief";

export type Coverage = Schemas["ReportCoverage"];

export type Evidence = Schemas["EvidenceOutput"];

export type Dimension = Schemas["DimensionOutput"];

export type QuestionReview = Schemas["QuestionReviewOutput"];

export type NextStep = Schemas["PracticeOutput"];

export type Report = Schemas["ReportOutput"];

export type TrendRecord = Schemas["TrendRecord"];

export type TrendStats = Schemas["TrendOutput"];

export const dimensionLabels: Record<string, string> = {
  knowledge: "专业能力",
  experience: "项目与经验",
  logic: "逻辑与结构",
  communication: "沟通表达",
  motivation: "岗位匹配",
};

export const scopeLabels: Record<string, string> = {
  full: "完整报告",
  partial: "部分报告",
  brief: "简短反馈",
};

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type GetReportResult = components["schemas"]["ReportOutput"];
export type RetryReportInput = { model_config_id?: string | null };
export type RetryReportResult = components["schemas"]["ReportOutput"];
export type ReevaluateReportInput = { model_config_id?: string | null };
export type ReevaluateReportResult = components["schemas"]["ReportOutput"];
export type CreateFeedbackInput = {
  target_type?: "report" | "question";
  target_id: string;
  rating: "useful" | "not_useful";
  comment?: string;
};
export type CreateFeedbackResult = components["schemas"]["FeedbackOutput"];
export type GetTrendResult = components["schemas"]["TrendOutput"];
export type ListReportSnapshotsParams = {
  limit?: number;
  before?: number | null;
};
export type ListReportSnapshotsResult =
  components["schemas"]["ReportSnapshotList"];
