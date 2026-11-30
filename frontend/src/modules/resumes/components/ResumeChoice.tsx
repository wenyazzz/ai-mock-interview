import { OptionCard } from "@/shared/components/ui";
import { FileText } from "lucide-react";
import type { ResumeChoiceProps } from "../types";
import { resumeStatus, resumeSummary } from "../utils/summary";
export function ResumeChoice({
  resume,
  selected,
  onSelect,
}: ResumeChoiceProps) {
  return (
    <OptionCard
      selected={selected}
      onClick={onSelect}
      title={
        <span className="row" style={{ paddingRight: 18 }}>
          <FileText size={17} />
          {resume.file_name}
        </span>
      }
    >
      <div className="row mt8">
        <span
          className={`badge ${resume.parse_status === "confirmed" ? "badge-success" : "badge-warning"}`}
        >
          {resumeStatus[resume.parse_status]}
        </span>
        {resume.is_default && <span className="badge badge-primary">默认</span>}
      </div>
      <p className="mt8">{resumeSummary(resume)}</p>
    </OptionCard>
  );
}
