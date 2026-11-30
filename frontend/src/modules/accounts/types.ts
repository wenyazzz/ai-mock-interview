import type { components } from "@/shared/contracts/generated/api";
type Schemas = components["schemas"];
export interface UserSettings {
  save_audio: boolean;
  auto_record: boolean;
  silence_seconds: number;
  default_duration: 15 | 30 | 45;
  default_type: "general" | "professional" | "hr";
  default_difficulty: "junior" | "mid" | "senior";
  default_persona: "gentle" | "standard" | "pressure";
  default_answer_mode: "voice" | "text";
}

export type User = Omit<
  Schemas["UserOutput"],
  "role" | "recruitment_stage" | "settings"
> & {
  role: "admin" | "member";
  recruitment_stage: "internship" | "campus";
  settings: UserSettings;
};

export type ExportTask = Schemas["ExportOutput"];

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type GetSetupStatusResult = components["schemas"]["SetupStatusOutput"];
export type CreateSetupAccountInput = {
  username: string;
  password: string;
  nickname: string;
};
export type CreateSetupAccountResult = User;
export type CompleteSetupInput = { skip_model?: boolean };
export type CompleteSetupResult = components["schemas"]["SetupCompleteOutput"];
export type LoginInput = { username: string; password: string };
export type LoginResult = User;
export type RegisterAccountResult = void;
export type RefreshSessionResult = components["schemas"]["SuccessOutput"];
export type LogoutResult = components["schemas"]["SuccessOutput"];
export type GetMeResult = User;
export type DeleteAccountInput = { password: string };
export type DeleteAccountResult = components["schemas"]["SuccessOutput"];
export type UpdateMeInput = {
  nickname?: string | null;
  recruitment_stage?: "internship" | "campus" | null;
  target_city?: string | null;
  settings?: {
    save_audio?: boolean | null;
    auto_record?: boolean | null;
    silence_seconds?: number | null;
    default_duration?: 15 | 30 | 45 | null;
    default_type?: "general" | "professional" | "hr" | null;
    default_difficulty?: "junior" | "mid" | "senior" | null;
    default_persona?: "gentle" | "standard" | "pressure" | null;
    default_answer_mode?: "voice" | "text" | null;
  } | null;
};
export type UpdateMeResult = User;
export type ChangePasswordInput = {
  old_password: string;
  new_password: string;
};
export type ChangePasswordResult = components["schemas"]["SuccessOutput"];
export type ClearPersonalDataInput = { password: string };
export type ClearPersonalDataResult = components["schemas"]["SuccessOutput"];
export type GetExportResult = components["schemas"]["ExportOutput"];
export type CreateExportResult = components["schemas"]["ExportOutput"];
export type DownloadExportResult = Blob;
