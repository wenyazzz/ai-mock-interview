"use client";
import { getResume, resumeFileUrl, updateResume } from "@/modules/resumes/api";

import { ResumeRetryActions } from "@/modules/resumes/components/ResumeRetryActions";
import type { ParsedResume } from "@/modules/resumes/types";
import {
  ConfirmModal,
  ErrorMessage,
  Loading,
  TagEditor,
} from "@/shared/components/ui";
import { safeReturnTo } from "@/modules/resumes/utils/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

const empty: ParsedResume = {
  education: [],
  internships: [],
  projects: [],
  skills: [],
};

export function ResumeDetailPage({ id }: { id: string }) {
  const router = useRouter();
  const search = useSearchParams();
  const client = useQueryClient();
  const returnTo = safeReturnTo(search.get("returnTo"));
  const resume = useQuery({
    queryKey: ["resumes", id],
    queryFn: () => getResume(id),
    refetchInterval: (query) =>
      query.state.data?.parse_status === "parsing" ? 2000 : false,
  });
  const [formDraft, setFormDraft] = useState<ParsedResume | null>(null);
  const form = formDraft ?? resume.data?.parsed ?? empty;
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [leave, setLeave] = useState(false);
  const [fieldError, setFieldError] = useState("");
  useEffect(() => {
    const protect = (event: BeforeUnloadEvent) => {
      if (dirty) {
        event.preventDefault();
      }
    };
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [dirty]);
  function update<K extends keyof ParsedResume>(
    key: K,
    value: ParsedResume[K],
  ) {
    setFormDraft({ ...form, [key]: value });
    setDirty(true);
  }
  async function save() {
    const incomplete =
      form.education.some((e) => !e.school.trim()) ||
      form.internships.some((e) => !e.company.trim()) ||
      form.projects.some((e) => !e.name.trim());
    if (incomplete) {
      setFieldError("请填写每条经历的学校、公司或项目名称。");
      return;
    }
    const invalidDate = [
      ...form.education,
      ...form.internships,
      ...form.projects,
    ].some((e) => e.start && e.end && e.end !== "至今" && e.end < e.start);
    if (invalidDate) {
      setFieldError("结束时间不能早于开始时间。");
      return;
    }
    setFieldError("");
    setError(null);
    setBusy(true);
    try {
      await updateResume(id, { parsed: form, confirmed: true });
      setDirty(false);
      await client.invalidateQueries({ queryKey: ["resumes"] });
      router.push(returnTo || "/resumes");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  function back() {
    if (dirty) setLeave(true);
    else router.push(returnTo || "/resumes");
  }
  if (resume.isPending) return <Loading />;
  if (!resume.data)
    return (
      <div className="page">
        <ErrorMessage error={resume.error} />
        <Link href="/resumes" className="btn btn-outline mt16">
          返回简历
        </Link>
      </div>
    );
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <button className="link-btn row small mb8" onClick={back}>
            <ArrowLeft size={14} />
            返回{returnTo ? "新建面试" : "我的简历"}
          </button>
          <h1>核对简历</h1>
          <p>{resume.data.file_name}</p>
        </div>
        <span className="badge badge-outline">版本 {resume.data.version}</span>
      </div>
      {resume.data.parse_status === "parsing" ? (
        <section className="card card-pad">
          <Loading text="正在解析你的教育、经历和技能…" />
          <p className="hint center">
            原文件已保存，解析完成后会显示可核对的结果。
          </p>
        </section>
      ) : resume.data.parse_status === "failed" ? (
        <section className="card card-pad">
          <h2>简历暂时未能解析</h2>
          <div className="mt12">
            <ErrorMessage
              error={
                resume.data.error_message ||
                "解析模型未能完成处理，请重试或更换解析模型。"
              }
            />
          </div>
          <ResumeRetryActions
            resumeId={id}
            returnTo={`/resumes/${id}${returnTo ? `?returnTo=${encodeURIComponent(returnTo)}` : ""}`}
            onRetried={() => {
              setFormDraft(null);
              setDirty(false);
              setError(null);
              setFieldError("");
            }}
          />
          <a
            href={resumeFileUrl(id)}
            className="btn btn-outline btn-sm mt16"
            target="_blank"
            rel="noreferrer"
          >
            查看已保存原文件
          </a>
        </section>
      ) : (
        <div className="resume-detail-grid">
          <section className="card card-pad resume-preview">
            <h2 className="mb12">原文件</h2>
            {resume.data.mime === "application/pdf" ? (
              <iframe
                title="原始简历 PDF 预览"
                className="file-preview"
                src={`${resumeFileUrl(id)}#toolbar=0`}
              />
            ) : (
              <div
                className="file-preview"
                style={{ padding: 20, height: "auto", minHeight: 320 }}
              >
                <p className="muted">
                  Word 文件可以下载后核对。右侧为去除联系方式后的结构化结果。
                </p>
                <a
                  className="btn btn-outline mt16"
                  href={resumeFileUrl(id)}
                  target="_blank"
                  rel="noreferrer"
                >
                  下载原文件
                </a>
                <div className="mt24">
                  {form.education.map((e, i) => (
                    <p key={i}>
                      {e.school} · {e.major}
                    </p>
                  ))}
                  {form.internships.map((e, i) => (
                    <div className="mt16" key={i}>
                      <b>
                        {e.company} · {e.role}
                      </b>
                      <p className="muted" style={{ whiteSpace: "pre-wrap" }}>
                        {e.description}
                      </p>
                    </div>
                  ))}
                  {form.projects.map((e, i) => (
                    <div className="mt16" key={i}>
                      <b>
                        {e.name} · {e.role}
                      </b>
                      <p className="muted" style={{ whiteSpace: "pre-wrap" }}>
                        {e.description}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
          <section className="card card-pad">
            <div className="alert alert-info mb16">
              姓名和联系方式不用于出题。请核对个人贡献和真实结果，再确认用于面试。
            </div>
            <h2>教育经历</h2>
            {form.education.map((entry, index) => (
              <div className="resume-entry" key={index}>
                <div className="resume-entry-head">
                  <b>教育 {index + 1}</b>
                  <button
                    className="btn btn-ghost btn-icon btn-sm"
                    aria-label={`删除教育 ${index + 1}`}
                    onClick={() =>
                      update(
                        "education",
                        form.education.filter((_, i) => i !== index),
                      )
                    }
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
                <div className="editor-two-col">
                  {(["school", "major", "degree", "start", "end"] as const).map(
                    (key) => (
                      <div className="field" key={key}>
                        <label
                          className="label"
                          htmlFor={`education-${index}-${key}`}
                        >
                          {
                            {
                              school: "学校",
                              major: "专业",
                              degree: "学历",
                              start: "开始时间",
                              end: "结束时间",
                            }[key]
                          }
                        </label>
                        <input
                          id={`education-${index}-${key}`}
                          className="input"
                          value={entry[key]}
                          onChange={(e) =>
                            update(
                              "education",
                              form.education.map((v, i) =>
                                i === index
                                  ? { ...v, [key]: e.target.value }
                                  : v,
                              ),
                            )
                          }
                        />
                      </div>
                    ),
                  )}
                </div>
              </div>
            ))}
            <button
              className="btn btn-outline btn-sm mt8"
              onClick={() =>
                update("education", [
                  ...form.education,
                  { school: "", major: "", degree: "", start: "", end: "" },
                ])
              }
            >
              <Plus size={14} />
              添加教育经历
            </button>
            <h2 className="mt24">实习经历</h2>
            {form.internships.map((entry, index) => (
              <div className="resume-entry" key={index}>
                <div className="resume-entry-head">
                  <b>实习 {index + 1}</b>
                  <button
                    className="btn btn-ghost btn-icon btn-sm"
                    aria-label={`删除实习 ${index + 1}`}
                    onClick={() =>
                      update(
                        "internships",
                        form.internships.filter((_, i) => i !== index),
                      )
                    }
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
                <div className="editor-two-col">
                  {(["company", "role", "start", "end"] as const).map((key) => (
                    <div className="field" key={key}>
                      <label
                        className="label"
                        htmlFor={`internship-${index}-${key}`}
                      >
                        {
                          {
                            company: "公司",
                            role: "角色",
                            start: "开始时间",
                            end: "结束时间",
                          }[key]
                        }
                      </label>
                      <input
                        className="input"
                        id={`internship-${index}-${key}`}
                        value={entry[key]}
                        onChange={(e) =>
                          update(
                            "internships",
                            form.internships.map((v, i) =>
                              i === index ? { ...v, [key]: e.target.value } : v,
                            ),
                          )
                        }
                      />
                    </div>
                  ))}
                </div>
                <div className="field">
                  <label
                    className="label"
                    htmlFor={`internship-${index}-description`}
                  >
                    工作与个人贡献
                  </label>
                  <textarea
                    className="textarea"
                    rows={4}
                    id={`internship-${index}-description`}
                    value={entry.description}
                    onChange={(e) =>
                      update(
                        "internships",
                        form.internships.map((v, i) =>
                          i === index
                            ? { ...v, description: e.target.value }
                            : v,
                        ),
                      )
                    }
                  />
                </div>
              </div>
            ))}
            <button
              className="btn btn-outline btn-sm mt8"
              onClick={() =>
                update("internships", [
                  ...form.internships,
                  {
                    company: "",
                    role: "",
                    start: "",
                    end: "",
                    description: "",
                  },
                ])
              }
            >
              <Plus size={14} />
              添加实习经历
            </button>
            <h2 className="mt24">课程、项目、研究与竞赛</h2>
            {form.projects.map((entry, index) => (
              <div className="resume-entry" key={index}>
                <div className="resume-entry-head">
                  <b>经历 {index + 1}</b>
                  <div className="row">
                    <button
                      className="btn btn-ghost btn-sm"
                      disabled={index === 0}
                      onClick={() => {
                        const next = [...form.projects];
                        [next[index - 1], next[index]] = [
                          next[index],
                          next[index - 1],
                        ];
                        update("projects", next);
                      }}
                    >
                      上移
                    </button>
                    <button
                      className="btn btn-ghost btn-icon btn-sm"
                      aria-label={`删除经历 ${index + 1}`}
                      onClick={() =>
                        update(
                          "projects",
                          form.projects.filter((_, i) => i !== index),
                        )
                      }
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
                <div className="field">
                  <label className="label" htmlFor={`project-${index}-type`}>
                    经历类型
                  </label>
                  <select
                    id={`project-${index}-type`}
                    className="select"
                    value={entry.type}
                    onChange={(e) =>
                      update(
                        "projects",
                        form.projects.map((v, i) =>
                          i === index
                            ? {
                                ...v,
                                type: e.target.value as typeof entry.type,
                              }
                            : v,
                        ),
                      )
                    }
                  >
                    <option value="course">课程</option>
                    <option value="project">项目</option>
                    <option value="research">研究</option>
                    <option value="competition">竞赛</option>
                  </select>
                </div>
                <div className="editor-two-col">
                  {(["name", "role", "start", "end"] as const).map((key) => (
                    <div className="field" key={key}>
                      <label
                        className="label"
                        htmlFor={`project-${index}-${key}`}
                      >
                        {
                          {
                            name: "名称",
                            role: "角色",
                            start: "开始时间",
                            end: "结束时间",
                          }[key]
                        }
                      </label>
                      <input
                        className="input"
                        id={`project-${index}-${key}`}
                        value={entry[key]}
                        onChange={(e) =>
                          update(
                            "projects",
                            form.projects.map((v, i) =>
                              i === index ? { ...v, [key]: e.target.value } : v,
                            ),
                          )
                        }
                      />
                    </div>
                  ))}
                </div>
                <div className="field">
                  <label
                    className="label"
                    htmlFor={`project-${index}-description`}
                  >
                    职责、方法和个人贡献
                  </label>
                  <textarea
                    className="textarea"
                    id={`project-${index}-description`}
                    rows={4}
                    value={entry.description}
                    onChange={(e) =>
                      update(
                        "projects",
                        form.projects.map((v, i) =>
                          i === index
                            ? { ...v, description: e.target.value }
                            : v,
                        ),
                      )
                    }
                  />
                </div>
                <div className="field">
                  <label
                    className="label"
                    htmlFor={`project-${index}-outcomes`}
                  >
                    实验或真实成果
                  </label>
                  <textarea
                    className="textarea"
                    id={`project-${index}-outcomes`}
                    rows={2}
                    value={entry.outcomes}
                    onChange={(e) =>
                      update(
                        "projects",
                        form.projects.map((v, i) =>
                          i === index ? { ...v, outcomes: e.target.value } : v,
                        ),
                      )
                    }
                  />
                </div>
                <TagEditor
                  label="技术栈"
                  value={entry.tech_stack || []}
                  onChange={(tech_stack) =>
                    update(
                      "projects",
                      form.projects.map((v, i) =>
                        i === index ? { ...v, tech_stack } : v,
                      ),
                    )
                  }
                />
              </div>
            ))}
            <button
              className="btn btn-outline btn-sm mt8"
              onClick={() =>
                update("projects", [
                  ...form.projects,
                  {
                    type: "project",
                    name: "",
                    role: "",
                    start: "",
                    end: "",
                    description: "",
                    tech_stack: [],
                    outcomes: "",
                  },
                ])
              }
            >
              <Plus size={14} />
              添加经历
            </button>
            <div className="mt24">
              <TagEditor
                label="技能"
                value={form.skills}
                onChange={(skills) => update("skills", skills)}
              />
            </div>
            {fieldError && (
              <p className="err mt12" role="alert">
                {fieldError}
              </p>
            )}
            <ErrorMessage error={error} />
            <div className="sticky-save">
              <button className="btn btn-outline" onClick={back}>
                取消
              </button>
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={save}
              >
                {busy
                  ? "正在保存…"
                  : returnTo
                    ? "确认并返回新建面试"
                    : "确认无误"}
              </button>
            </div>
          </section>
        </div>
      )}
      <ConfirmModal
        open={leave}
        onOpenChange={setLeave}
        title="放弃未保存的修改？"
        description="本次修改尚未保存，离开后将丢失。"
        confirmText="放弃修改并离开"
        onConfirm={() => {
          setDirty(false);
          router.push(returnTo || "/resumes");
        }}
      />
    </div>
  );
}
