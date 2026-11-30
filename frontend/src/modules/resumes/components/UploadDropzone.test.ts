import type { Resume } from "@/modules/resumes/types";
import { resumeSummary } from "@/modules/resumes/utils/summary";
import { describe, expect, it } from "vitest";

describe("上传后尚未解析的简历", () => {
  it("异步解析刚登记时空结构不会使列表或向导崩溃", () => {
    const uploaded = { parse_status: "parsing", parsed: {} } as Resume;
    expect(resumeSummary(uploaded)).toBe("解析后展示经历摘要");
  });
});
