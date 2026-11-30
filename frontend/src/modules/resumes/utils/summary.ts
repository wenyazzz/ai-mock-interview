import type { Resume } from "../types";
export function resumeSummary(resume: Resume) {
  if (!resume.parsed || resume.parse_status === "parsing")
    return "解析后展示经历摘要";
  const counts = { project: 0, course: 0, research: 0, competition: 0 };
  for (const project of resume.parsed.projects || []) counts[project.type] += 1;
  return (
    [
      resume.parsed.internships?.length
        ? `${resume.parsed.internships.length} 段实习`
        : "",
      counts.project ? `${counts.project} 个项目` : "",
      counts.course ? `${counts.course} 个课程项目` : "",
      counts.research ? `${counts.research} 段研究` : "",
      counts.competition ? `${counts.competition} 项竞赛` : "",
    ]
      .filter(Boolean)
      .join(" · ") || "已解析教育与技能信息"
  );
}

export const resumeStatus: Record<string, string> = {
  parsing: "解析中",
  parsed: "待确认",
  confirmed: "已确认",
  failed: "解析失败",
};
