import type { components } from "@/shared/contracts/generated/api";
type Schemas = components["schemas"];
export type ParsedResume = {
  education: Schemas["Education"][];
  internships: Schemas["Internship"][];
  projects: (Omit<Schemas["ResumeProject"], "tech_stack"> & {
    tech_stack: string[];
  })[];
  skills: string[];
};

export type Resume = Omit<Schemas["ResumeOutput"], "parsed"> & {
  parsed: ParsedResume | null;
};

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type UploadResumeResult = Resume;
export type ListResumesParams = { cursor?: string | null; limit?: number };
export type ListResumesResult = { items: Resume[]; next_cursor: string | null };
export type RetryResumeInput = { model_config_id?: string | null };
export type RetryResumeResult = Resume;
export type GetResumeResult = Resume;
export type UpdateResumeInput = {
  parsed?: {
    education?: Array<{
      start?: string;
      end?: string;
      school: string;
      major?: string;
      degree?: string;
    }>;
    internships?: Array<{
      start?: string;
      end?: string;
      company: string;
      role?: string;
      description?: string;
    }>;
    projects?: Array<{
      start?: string;
      end?: string;
      type?: "course" | "project" | "research" | "competition";
      name: string;
      role?: string;
      description?: string;
      tech_stack?: Array<string>;
      outcomes?: string;
    }>;
    skills?: Array<string>;
  } | null;
  confirmed?: boolean | null;
  is_default?: boolean | null;
};
export type UpdateResumeResult = Resume;
export type DeleteResumeResult = components["schemas"]["SuccessOutput"];
export type DownloadResumeResult = Blob;

export type ResumeChoiceProps = {
  resume: Resume;
  selected: boolean;
  onSelect: () => void;
};
