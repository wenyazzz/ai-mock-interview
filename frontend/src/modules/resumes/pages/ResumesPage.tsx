"use client";
import { deleteResume, listResumes, updateResume } from "@/modules/resumes/api";

import { ResumeRetryActions } from "@/modules/resumes/components/ResumeRetryActions";
import { UploadDropzone } from "@/modules/resumes/components/UploadDropzone";
import type { Resume } from "@/modules/resumes/types";
import { resumeStatus, resumeSummary } from "@/modules/resumes/utils/summary";
import { ConfirmModal, ErrorMessage, Loading } from "@/shared/components/ui";
import { displayDate } from "@/shared/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

export function ResumesPage() {
  const client = useQueryClient();
  const [deleting, setDeleting] = useState<Resume | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const resumes = useQuery({
    queryKey: ["resumes"],
    queryFn: () => listResumes({}),
    refetchInterval: (query) =>
      query.state.data?.items.some((r) => r.parse_status === "parsing")
        ? 2000
        : false,
  });
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setError(null);
    try {
      await deleteResume(deleting.id);
      await client.invalidateQueries({ queryKey: ["resumes"] });
      setDeleting(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function makeDefault(id: string) {
    setError(null);
    try {
      await updateResume(id, { is_default: true });
      await client.invalidateQueries({ queryKey: ["resumes"] });
    } catch (e) {
      setError(e);
    }
  }
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>我的简历</h1>
          <p>准备好经历，让每一场面试更有针对性。最多保存 5 份。</p>
        </div>
      </div>
      <UploadDropzone
        disabled={(resumes.data?.items.length || 0) >= 5}
        onUploaded={async () => {
          await client.invalidateQueries({ queryKey: ["resumes"] });
        }}
      />
      <ErrorMessage
        error={resumes.error || error}
        retry={() => resumes.refetch()}
      />
      {resumes.isPending ? (
        <Loading />
      ) : (
        <div className="resume-grid mt24">
          {resumes.data?.items.map((resume) => (
            <section className="card card-pad" key={resume.id}>
              <div className="row g12">
                <span className="avatar">
                  <FileText size={18} />
                </span>
                <div className="grow">
                  <h2 style={{ fontSize: 15, overflowWrap: "anywhere" }}>
                    {resume.file_name}
                  </h2>
                  <p className="small muted">
                    {displayDate(resume.created_at)} 上传 ·{" "}
                    {(resume.size / 1024).toFixed(0)} KB
                  </p>
                </div>
              </div>
              <div className="row mt16">
                <span
                  className={`badge ${resume.parse_status === "confirmed" ? "badge-success" : resume.parse_status === "failed" ? "badge-danger" : "badge-warning"}`}
                >
                  {resumeStatus[resume.parse_status]}
                </span>
                {resume.is_default && (
                  <span className="badge badge-primary">默认</span>
                )}
              </div>
              <p className="small muted mt12">{resumeSummary(resume)}</p>
              {resume.error_message && (
                <p className="small bad mt8">{resume.error_message}</p>
              )}
              {resume.parse_status === "failed" && (
                <ResumeRetryActions resumeId={resume.id} />
              )}
              <div className="resume-actions">
                <Link
                  className="btn btn-outline btn-sm"
                  href={`/resumes/${resume.id}`}
                >
                  {resume.parse_status === "parsed"
                    ? "核对解析结果"
                    : "查看与编辑"}
                </Link>
                <div className="row">
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={() => makeDefault(resume.id)}
                    disabled={
                      resume.is_default || resume.parse_status !== "confirmed"
                    }
                  >
                    设为默认
                  </button>
                  <button
                    aria-label={`删除 ${resume.file_name}`}
                    className="btn btn-ghost btn-icon btn-sm bad"
                    onClick={() => {
                      setError(null);
                      setDeleting(resume);
                    }}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
            </section>
          ))}
        </div>
      )}
      {!resumes.isPending && !resumes.data?.items.length && (
        <p className="muted center mt24">
          上传后，面试官会根据你的课程、项目、研究或实习经历提问。
        </p>
      )}
      <ConfirmModal
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="删除这份简历？"
        description="原文件和解析结果都会删除，无法恢复。已创建面试中的脱敏快照会随该面试保留。"
        confirmText="删除简历"
        onConfirm={remove}
        busy={busy}
        error={error}
      />
    </div>
  );
}
