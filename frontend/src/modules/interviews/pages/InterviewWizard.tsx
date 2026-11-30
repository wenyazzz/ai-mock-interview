"use client";
import { cancelInterview, endInterview } from "@/modules/interviews/api";
import { JobDescription } from "@/modules/interviews/components/JobDescription";

import { getMe } from "@/modules/accounts/api";
import {
  createInterview,
  getInterview,
  listInterviews,
} from "@/modules/interviews/api";
import {
  getModelAssignments,
  getSpeechSettings,
} from "@/modules/model_config/api";
import {
  createJobTarget,
  listPositions,
  updateJobTarget,
} from "@/modules/positions/api";
import { listResumes } from "@/modules/resumes/api";

import { KnowledgeSelection } from "@/modules/interviews/components/KnowledgeSelection";
import type {
  AnswerMode,
  Difficulty,
  Interview,
  InterviewType,
  Persona,
  Stage,
} from "@/modules/interviews/types";
import {
  difficultyLabels,
  personaLabels,
  stageLabels,
  typeLabels,
} from "@/modules/interviews/types";
import { speechPreviewSource } from "@/modules/model_config/api";
import type { Resume, ResumeChoiceProps } from "@/modules/resumes/types";
import {
  ConfirmModal,
  ErrorMessage,
  Loading,
  Modal,
  OptionCard,
  Segments,
  TagEditor,
} from "@/shared/components/ui";
import { useAudioPreview } from "@/shared/hooks/useAudioPreview";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, Search, Volume2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { ComponentType } from "react";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";

type Draft = {
  knowledge_base_ids: string[];
  use_question_bank: boolean;
  stage: Stage | "";
  source: "template" | "jd";
  position_id: string;
  jd_text: string;
  company: string;
  title: string;
  skills: string[];
  summary: string;
  target_id: string;
  resume_id: string | null;
  resume_chosen: boolean;
  type: InterviewType;
  duration_min: 15 | 30 | 45;
  difficulty: Difficulty;
  persona: Persona;
  answer_mode: AnswerMode;
  experience_mode: "practice" | "realistic";
  voice: string;
  completed: number;
};
const initial: Draft = {
  knowledge_base_ids: [],
  use_question_bank: false,
  stage: "",
  source: "template",
  position_id: "",
  jd_text: "",
  company: "",
  title: "",
  skills: [],
  summary: "",
  target_id: "",
  resume_id: null,
  resume_chosen: false,
  type: "general",
  duration_min: 30,
  difficulty: "junior",
  persona: "standard",
  answer_mode: "voice",
  experience_mode: "practice",
  voice: "default",
  completed: 1,
};
const draftKey = "interview-draft-v1";
const subscribeHydration = () => () => {};
const clientReady = () => true;
const serverReady = () => false;

export function InterviewWizard({
  ResumeUploader,
  ResumeChoice,
}: {
  ResumeChoice: ComponentType<ResumeChoiceProps>;
  ResumeUploader: ComponentType<{
    onUploaded: (resume: Resume) => void | Promise<void>;
    disabled?: boolean;
  }>;
}) {
  const router = useRouter();
  const search = useSearchParams();
  const repeat = search.get("repeat");
  const client = useQueryClient();
  const step = Math.max(1, Math.min(4, Number(search.get("step")) || 1));
  const [draftValue, setDraft] = useState<Draft>(() => {
    if (typeof window === "undefined") return initial;
    let restored = initial;
    try {
      const saved = sessionStorage.getItem(draftKey);
      restored = saved ? { ...initial, ...JSON.parse(saved) } : initial;
    } catch {}
    const knowledgeBase = search.get("knowledge_base_id");
    return knowledgeBase
      ? {
          ...restored,
          knowledge_base_ids: [knowledgeBase],
          use_question_bank:
            restored.type !== "hr" &&
            search.get("use_question_bank") === "true",
        }
      : restored;
  });
  const loaded = useSyncExternalStore(
    subscribeHydration,
    clientReady,
    serverReady,
  );
  const [filter, setFilter] = useState("全部");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [modelDialog, setModelDialog] = useState(false);
  const [active, setActive] = useState<Interview | null>(null);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [restoredRepeat, setRestoredRepeat] = useState<string | null>(null);
  const restoringRepeat = !!repeat && restoredRepeat !== repeat;
  const user = useQuery({ queryKey: ["me"], queryFn: () => getMe() });
  const positions = useQuery({
    queryKey: ["positions"],
    queryFn: () => listPositions({}),
  });
  const resumes = useQuery({
    queryKey: ["resumes"],
    queryFn: () => listResumes({}),
    refetchInterval: (q) =>
      q.state.data?.items.some((r) => r.parse_status === "parsing")
        ? 2000
        : false,
  });
  const models = useQuery({
    queryKey: ["model-assignments"],
    queryFn: () => getModelAssignments(),
  });
  const speech = useQuery({
    queryKey: ["speech-settings"],
    queryFn: () => getSpeechSettings(),
  });
  const { previewing, previewError, preview } = useAudioPreview(
    speechPreviewSource(speech.data),
  );
  const draft: Draft = useMemo(
    () =>
      draftValue.stage || !user.data
        ? draftValue
        : {
            ...draftValue,
            stage: user.data.recruitment_stage,
            type: user.data.settings.default_type,
            duration_min: user.data.settings.default_duration,
            difficulty: user.data.settings.default_difficulty,
            persona: user.data.settings.default_persona,
            answer_mode: user.data.settings.default_answer_mode,
          },
    [draftValue, user.data],
  );
  useEffect(() => {
    if (!loaded || restoringRepeat) return;
    try {
      sessionStorage.setItem(draftKey, JSON.stringify(draft));
    } catch {
      return;
    }
  }, [draft, loaded, restoringRepeat]);
  useEffect(() => {
    if (!loaded || !repeat || restoredRepeat === repeat) return;
    let active = true;
    getInterview(repeat)
      .then((interview) => {
        if (!active) return;
        setDraft({
          ...initial,
          stage: interview.recruitment_stage,
          target_id: interview.job_target_id || "",
          resume_id: interview.resume_id || null,
          knowledge_base_ids: interview.knowledge_base_ids || [],
          use_question_bank: interview.use_question_bank || false,
          resume_chosen: true,
          title: interview.position_name,
          company: interview.company,
          type: interview.type,
          duration_min: interview.duration_min as Draft["duration_min"],
          difficulty: interview.difficulty,
          persona: interview.persona,
          answer_mode: interview.answer_mode,
          experience_mode: interview.experience_mode || "practice",
          voice: interview.voice,
          completed: interview.job_target_id ? 4 : 1,
        });
        setRestoredRepeat(repeat);
        if (!interview.job_target_id)
          router.replace(
            `/interviews/new?repeat=${encodeURIComponent(repeat)}&step=1`,
          );
      })
      .catch((failure) => {
        if (!active) return;
        setDraft(initial);
        setRestoredRepeat(repeat);
        setError(failure);
        router.replace(
          `/interviews/new?repeat=${encodeURIComponent(repeat)}&step=1`,
        );
      });
    return () => {
      active = false;
    };
  }, [repeat, loaded, restoredRepeat, router]);
  const selectedPosition = positions.data?.items.find(
    (p) => p.id === draft.position_id,
  );
  const selectedResume = resumes.data?.items.find(
    (r) => r.id === draft.resume_id,
  );
  const available =
    positions.data?.items.filter(
      (p) =>
        p.enabled &&
        (filter === "全部" || p.category === filter) &&
        `${p.name} ${p.description} ${p.skills.join(" ")} ${p.default_jd}`
          .toLowerCase()
          .includes(query.toLowerCase()),
    ) || [];
  function update(values: Partial<Draft>) {
    setDraft((previous) => ({
      ...(!previous.stage && user.data
        ? {
            ...previous,
            stage: user.data.recruitment_stage,
            type: user.data.settings.default_type,
            duration_min: user.data.settings.default_duration,
            difficulty: user.data.settings.default_difficulty,
            persona: user.data.settings.default_persona,
            answer_mode: user.data.settings.default_answer_mode,
          }
        : previous),
      ...values,
    }));
    setError(null);
  }
  function go(next: number) {
    const params = new URLSearchParams(search.toString());
    params.set("step", String(next));
    router.replace(`/interviews/new?${params.toString()}`);
    setError(null);
  }
  async function parseTarget() {
    if (!draft.stage) throw new Error("请选择实习或校招");
    if (draft.source === "template" && !draft.position_id && !draft.target_id)
      throw new Error("请选择一个目标岗位");
    if (
      draft.source === "jd" &&
      (draft.jd_text.trim().length < 50 || draft.jd_text.length > 5000)
    )
      throw new Error(
        draft.jd_text.length > 5000
          ? "JD 最多 5000 字"
          : "JD 内容太短，至少 50 字",
      );
    const target = await createJobTarget({
      position_id: draft.source === "template" ? draft.position_id : null,
      jd_text: draft.source === "jd" ? draft.jd_text : undefined,
      company: draft.company,
      ...(draft.title ? { title: draft.title } : {}),
      ...(draft.skills.length ? { skills: draft.skills } : {}),
      ...(draft.summary ? { assessment_summary: draft.summary } : {}),
    });
    update({
      target_id: target.id,
      title: target.title,
      skills: target.parsed.skills || [],
      summary: target.parsed.assessment_summary || "",
      company: target.company,
    });
    return target;
  }
  async function next() {
    setError(null);
    setBusy(true);
    try {
      if (step === 1) {
        if (!draft.target_id) await parseTarget();
        else if (draft.position_id || draft.source === "jd")
          await updateJobTarget(draft.target_id, {
            title: draft.title,
            company: draft.company,
            parsed: { skills: draft.skills, assessment_summary: draft.summary },
          });
        if (!draft.stage) throw new Error("请选择实习或校招");
      }
      if (step === 2 && !draft.resume_chosen) {
        const defaultResume = resumes.data?.items.find(
          (r) => r.is_default && r.parse_status === "confirmed",
        );
        if (defaultResume)
          update({ resume_id: defaultResume.id, resume_chosen: true });
        else throw new Error("请选择一份简历，或选择不使用简历");
      }
      update({ completed: Math.max(draft.completed, step + 1) });
      go(step + 1);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function create() {
    setError(null);
    const resolved = models.data?.resolved;
    if (
      !resolved ||
      ["interviewer", "judge", "reporter"].some(
        (key) => !resolved[key as "interviewer"]?.last_test?.ok,
      )
    ) {
      setModelDialog(true);
      return;
    }
    if (draft.resume_id && selectedResume?.parse_status !== "confirmed") {
      setError(
        new Error(
          selectedResume?.parse_status === "parsing"
            ? "简历正在解析，完成并核对后才能开始。"
            : "请先核对所选简历，或选择不使用简历。",
        ),
      );
      return;
    }
    if (!draft.target_id || !draft.stage) {
      go(1);
      setError(new Error("请先完成目标岗位设置。"));
      return;
    }
    setBusy(true);
    try {
      const result = await createInterview(
        {
          job_target_id: draft.target_id,
          resume_id: draft.resume_id,
          knowledge_base_ids: draft.knowledge_base_ids,
          use_question_bank: draft.type !== "hr" && draft.use_question_bank,
          recruitment_stage: draft.stage,
          type: draft.type,
          duration_min: draft.duration_min,
          difficulty: draft.difficulty,
          persona: draft.persona,
          answer_mode: draft.answer_mode,
          experience_mode: draft.experience_mode,
          voice: draft.voice,
        },
        {
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
          },
        },
      );
      try {
        sessionStorage.removeItem(draftKey);
      } catch {}
      await client.invalidateQueries({ queryKey: ["interviews"] });
      router.push(`/room/${result.id}`);
    } catch (e) {
      const code = (e as { code?: string }).code;
      if (code === "INTERVIEW_ALREADY_ACTIVE") {
        const list = await listInterviews({ limit: 50 });
        setActive(
          list.items.find((i) =>
            ["preparing", "ready", "in_progress"].includes(i.status),
          ) || null,
        );
      } else if (code === "MODEL_NOT_CONFIGURED") setModelDialog(true);
      else setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function endActive() {
    if (!active) return;
    setBusy(true);
    try {
      await (active.started_at
        ? endInterview(active.id, { reason: "user_end" })
        : cancelInterview(active.id));
      setActive(null);
      setConfirmEnd(false);
      await client.invalidateQueries({ queryKey: ["interviews"] });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (!loaded || positions.isPending || restoringRepeat) return <Loading />;
  return (
    <div className="page narrow">
      <div className="page-head">
        <div>
          <h1>新建面试</h1>
          <p>
            完成 4 步设置后，进入面试准备。设置会自动保存，刷新页面不会丢失。
          </p>
        </div>
      </div>
      <div className="card">
        <div className="card-head">
          <div className="steps grow">
            {["目标岗位", "简历", "面试设置", "确认"].map((label, index) => (
              <div style={{ display: "contents" }} key={label}>
                {index > 0 && <span className="step-line" />}
                <button
                  className={`step ${step === index + 1 ? "cur" : draft.completed > index + 1 ? "done" : ""}`}
                  onClick={() => {
                    if (index + 1 <= draft.completed) go(index + 1);
                  }}
                  disabled={index + 1 > draft.completed}
                >
                  <span className="n">
                    {draft.completed > index + 1 ? (
                      <Check size={12} />
                    ) : (
                      index + 1
                    )}
                  </span>
                  {label}
                </button>
              </div>
            ))}
          </div>
        </div>
        <div className="card-body">
          {step === 1 && (
            <>
              <div className="field">
                <label className="label">
                  求职阶段 <span className="bad">*</span>
                </label>
                <Segments
                  label="求职阶段"
                  value={draft.stage}
                  options={[
                    { value: "internship", label: "实习" },
                    { value: "campus", label: "校招" },
                  ]}
                  onChange={(stage) => update({ stage: stage as Stage })}
                />
                <span className="hint">
                  出题与评分按所选阶段和 JD，不按工作年限推断水平。
                </span>
              </div>
              <div className="tabs mb16">
                <button
                  className={`tab ${draft.source === "template" ? "on" : ""}`}
                  onClick={() => update({ source: "template", target_id: "" })}
                >
                  从岗位库选择
                </button>
                <button
                  className={`tab ${draft.source === "jd" ? "on" : ""}`}
                  onClick={() =>
                    update({
                      source: "jd",
                      target_id: "",
                      title: "",
                      skills: [],
                      summary: "",
                    })
                  }
                >
                  粘贴招聘 JD
                </button>
              </div>
              {draft.source === "template" ? (
                <>
                  {draft.target_id && !draft.position_id && (
                    <div className="alert alert-info mb16">
                      <div>
                        <b>{draft.title}</b>
                        {draft.company && (
                          <p className="small mt8">{draft.company}</p>
                        )}
                        <p className="small mt8">
                          已沿用原岗位要求和考察范围。可以直接继续，或选择其他岗位。
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="search mb16">
                    <Search
                      size={16}
                      style={{ position: "absolute", left: 12, top: 11 }}
                    />
                    <input
                      className="input"
                      style={{ paddingLeft: 36 }}
                      aria-label="搜索岗位"
                      placeholder="搜索岗位，如：后端、Agent"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </div>
                  <div className="pills mb16">
                    {["全部", "前端", "后端", "Agent", "算法", "具身智能"].map(
                      (cat) => (
                        <button
                          key={cat}
                          className={`pill ${filter === cat ? "on" : ""}`}
                          onClick={() => setFilter(cat)}
                        >
                          {cat}
                        </button>
                      ),
                    )}
                  </div>
                  <div className="grid3 position-grid">
                    {available.map((position) => (
                      <OptionCard
                        key={position.id}
                        selected={position.id === draft.position_id}
                        onClick={() =>
                          update({
                            position_id: position.id,
                            target_id: "",
                            jd_text: "",
                            company: "",
                            title: position.name,
                            skills: position.skills,
                            summary: position.description,
                          })
                        }
                        title={position.name}
                      >
                        {position.category} · {position.description}
                      </OptionCard>
                    ))}
                  </div>
                  {!available.length && (
                    <p className="muted center mt16">
                      没有匹配的岗位，可以粘贴招聘 JD。
                    </p>
                  )}
                  <p className="hint mt16">
                    首批方向覆盖前端、后端、Agent、算法与具身智能，其他岗位可使用自定义
                    JD。
                  </p>
                  <JobDescription text={selectedPosition?.default_jd} />
                  {selectedPosition && (
                    <div className="field mt16">
                      <label className="label" htmlFor="target-summary">
                        考察范围摘要（可修改）
                      </label>
                      <textarea
                        id="target-summary"
                        className="textarea"
                        rows={3}
                        value={draft.summary}
                        onChange={(e) =>
                          update({ summary: e.target.value, target_id: "" })
                        }
                      />
                    </div>
                  )}
                </>
              ) : (
                <>
                  <div className="field">
                    <label className="label" htmlFor="jd-text">
                      招聘 JD
                    </label>
                    <textarea
                      id="jd-text"
                      className="textarea"
                      rows={8}
                      value={draft.jd_text}
                      maxLength={5000}
                      placeholder="粘贴岗位职责、任职要求和加分项"
                      onChange={(e) =>
                        update({
                          jd_text: e.target.value,
                          target_id: "",
                          title: "",
                          skills: [],
                          summary: "",
                        })
                      }
                    />
                    <div className="row between hint">
                      <span>50~5000 字</span>
                      <span>{draft.jd_text.length} / 5000</span>
                    </div>
                  </div>
                  <div className="field">
                    <label className="label" htmlFor="company">
                      公司名称（选填）
                    </label>
                    <input
                      id="company"
                      className="input"
                      maxLength={50}
                      value={draft.company}
                      onChange={(e) =>
                        update({ company: e.target.value, target_id: "" })
                      }
                    />
                  </div>
                  <button
                    className="btn btn-soft"
                    onClick={async () => {
                      setBusy(true);
                      setError(null);
                      try {
                        await parseTarget();
                      } catch (e) {
                        setError(e);
                      } finally {
                        setBusy(false);
                      }
                    }}
                    disabled={busy}
                  >
                    {busy ? "正在解析…" : "解析岗位重点"}
                  </button>
                  {draft.target_id && (
                    <div className="card card-pad mt16">
                      <h3 className="mb12">核对解析结果</h3>
                      <div className="field">
                        <label className="label" htmlFor="job-title">
                          岗位名称
                        </label>
                        <input
                          id="job-title"
                          className="input"
                          value={draft.title}
                          onChange={(e) => update({ title: e.target.value })}
                        />
                      </div>
                      <TagEditor
                        value={draft.skills}
                        onChange={(skills) => update({ skills })}
                      />
                      <div className="field">
                        <label className="label" htmlFor="summary">
                          考察范围摘要
                        </label>
                        <textarea
                          id="summary"
                          className="textarea"
                          rows={3}
                          value={draft.summary}
                          onChange={(e) => update({ summary: e.target.value })}
                        />
                      </div>
                      <span className="hint">
                        只展示将考察的能力范围，不提前展示题目。
                      </span>
                    </div>
                  )}
                </>
              )}
            </>
          )}
          {step === 2 && (
            <>
              <p className="muted mb16">
                面试官将围绕你的真实经历追问。简历里的姓名和联系方式不发送给模型。
              </p>
              <div className="grid2">
                {resumes.data?.items.map((resume) => (
                  <div key={resume.id}>
                    <ResumeChoice
                      resume={resume}
                      selected={
                        draft.resume_id === resume.id && draft.resume_chosen
                      }
                      onSelect={() =>
                        update({ resume_id: resume.id, resume_chosen: true })
                      }
                    />
                    {resume.parse_status === "parsed" && (
                      <Link
                        className="small"
                        href={`/resumes/${resume.id}?returnTo=${encodeURIComponent("/interviews/new?step=2")}`}
                      >
                        核对这份简历
                      </Link>
                    )}
                  </div>
                ))}
                <OptionCard
                  selected={draft.resume_chosen && !draft.resume_id}
                  onClick={() =>
                    update({ resume_id: null, resume_chosen: true })
                  }
                  title="不使用简历"
                >
                  根据岗位要求，围绕你描述的课程、项目或研究经历提问。
                </OptionCard>
                <ResumeUploader
                  disabled={(resumes.data?.items.length || 0) >= 5}
                  onUploaded={async (resume) => {
                    update({ resume_id: resume.id, resume_chosen: true });
                    await client.invalidateQueries({ queryKey: ["resumes"] });
                  }}
                />
              </div>
              {draft.resume_chosen && !draft.resume_id && (
                <div className="alert alert-info mt16">
                  面试官会先请你描述一段课程、研究或个人经历，再继续追问。
                </div>
              )}
            </>
          )}
          {step === 3 && (
            <>
              <label className="label">面试类型</label>
              <div className="grid3 mt8 mb16">
                {[
                  {
                    value: "general",
                    desc: "自我介绍 → 经历深挖 → 专业问题 → 动机 → 反问",
                  },
                  {
                    value: "professional",
                    desc: "简短自我介绍 → 专业知识 → 场景与方案 → 反问",
                  },
                  {
                    value: "hr",
                    desc: "自我介绍 → 求职动机 → 行为经历 → 职业规划",
                  },
                ].map((type) => (
                  <OptionCard
                    key={type.value}
                    title={typeLabels[type.value]}
                    selected={draft.type === type.value}
                    onClick={() =>
                      update({
                        type: type.value as InterviewType,
                        use_question_bank:
                          type.value === "hr" ? false : draft.use_question_bank,
                      })
                    }
                  >
                    {type.desc}
                  </OptionCard>
                ))}
              </div>
              <div className="form-row">
                <label className="label">时长</label>
                <div>
                  <Segments
                    label="时长"
                    value={draft.duration_min}
                    options={[15, 30, 45].map((n) => ({
                      value: n as 15 | 30 | 45,
                      label: `${n} 分钟`,
                    }))}
                    onChange={(duration_min) => update({ duration_min })}
                  />
                  <p className="hint mt8">
                    时长是预算上限，达到本场考察要求后可以提前结束。
                  </p>
                </div>
              </div>
              <div className="form-row">
                <label className="label">难度</label>
                <div>
                  <Segments
                    label="难度"
                    value={draft.difficulty}
                    options={Object.entries(difficultyLabels).map(
                      ([value, label]) => ({
                        value: value as Difficulty,
                        label,
                      }),
                    )}
                    onChange={(difficulty) => update({ difficulty })}
                  />
                  <p className="hint mt8">
                    均按{stageLabels[draft.stage]}和 JD 要求考察。
                  </p>
                </div>
              </div>
              <KnowledgeSelection
                selected={draft.knowledge_base_ids}
                useBank={draft.use_question_bank}
                allowBank={draft.type !== "hr"}
                onChange={(knowledge_base_ids, use_question_bank) =>
                  update({ knowledge_base_ids, use_question_bank })
                }
              />
              <div className="form-row">
                <label className="label">面试官风格</label>
                <div>
                  <Segments
                    label="面试官风格"
                    value={draft.persona}
                    options={Object.entries(personaLabels).map(
                      ([value, label]) => ({ value: value as Persona, label }),
                    )}
                    onChange={(persona) => update({ persona })}
                  />
                  <p className="hint mt8">
                    风格影响语气和追问方式，评分标准相同。
                  </p>
                  {draft.persona === "pressure" && (
                    <div className="alert alert-warning mt8">
                      高压风格会频繁追问和质疑，这是练习的一部分。
                    </div>
                  )}
                </div>
              </div>
              <div className="form-row">
                <label className="label">练习方式</label>
                <div>
                  <Segments
                    label="练习方式"
                    value={draft.experience_mode || "practice"}
                    options={[
                      { value: "practice", label: "练习模式" },
                      { value: "realistic", label: "实战模式" },
                    ]}
                    onChange={(experience_mode) => update({ experience_mode })}
                  />
                  <p className="hint mt8">
                    练习模式展开记录；实战模式聚焦当前问题，保留字幕、思考和更正入口。
                  </p>
                </div>
              </div>
              <div className="form-row">
                <label className="label">作答方式</label>
                <div>
                  <Segments
                    label="作答方式"
                    value={draft.answer_mode}
                    options={[
                      { value: "voice", label: "语音" },
                      { value: "text", label: "文字" },
                    ]}
                    onChange={(answer_mode) => update({ answer_mode })}
                  />
                  <p className="hint mt8">
                    面试中可以切换；语音不可用时支持文字作答。
                  </p>
                </div>
              </div>
              <div className="form-row">
                <label className="label">面试官声音</label>
                <div>
                  <div className="row wrap">
                    <span className="small">
                      {speech.data?.tts === "openai"
                        ? `${speech.data.tts_model} · ${speech.data.tts_voice}`
                        : speech.data?.tts === "edge"
                          ? `微软神经语音 · ${speech.data.edge_voice === "zh-CN-XiaoxiaoNeural" ? "晓晓" : speech.data.edge_voice === "zh-CN-YunxiNeural" ? "云希" : speech.data.edge_voice}`
                          : speech.data?.tts === "disabled"
                            ? "已关闭播报"
                            : speech.data?.browser_voice &&
                                speech.data.browser_voice !== "default"
                              ? speech.data.browser_voice
                              : "浏览器默认中文声音"}
                    </span>
                    <button
                      className="btn btn-ghost btn-sm"
                      disabled={!speech.data || speech.data.tts === "disabled"}
                      onClick={() => void preview()}
                    >
                      <Volume2 size={15} />
                      {previewing ? "停止试听" : "试听"}
                    </button>
                    <Link
                      className="link-btn small"
                      href="/settings?tab=speech&returnTo=%2Finterviews%2Fnew%3Fstep%3D3"
                    >
                      配置语音模型与音色
                    </Link>
                  </div>
                  <ErrorMessage error={previewError || speech.error} />
                </div>
              </div>
            </>
          )}
          {step === 4 && (
            <>
              {[
                { label: "求职阶段", value: stageLabels[draft.stage], edit: 1 },
                {
                  label: "目标岗位",
                  value: draft.title || selectedPosition?.name || "请选择岗位",
                  edit: 1,
                },
                {
                  label: "简历",
                  value: draft.resume_id
                    ? selectedResume?.file_name || "所选简历已删除，请重新选择"
                    : "不使用简历",
                  edit: 2,
                },
                {
                  label: "面试类型",
                  value: `${typeLabels[draft.type]} · ${draft.duration_min} 分钟 · ${difficultyLabels[draft.difficulty]}`,
                  edit: 3,
                },
                {
                  label: "知识资料",
                  value: draft.knowledge_base_ids.length
                    ? `${draft.knowledge_base_ids.length} 个知识库${draft.use_question_bank ? " · 优先使用已启用题目" : " · 作为参考资料"}`
                    : "使用内置岗位资料",
                  edit: 3,
                },
                {
                  label: "面试官",
                  value: personaLabels[draft.persona],
                  edit: 3,
                },
                {
                  label: "作答方式",
                  value:
                    draft.answer_mode === "voice"
                      ? "语音，可切换文字"
                      : "文字，可切换语音",
                  edit: 3,
                },
              ].map((item) => (
                <div className="sum-row" key={item.label}>
                  <span className="muted">{item.label}</span>
                  <span>{item.value}</span>
                  <button className="link-btn" onClick={() => go(item.edit)}>
                    修改
                  </button>
                </div>
              ))}
              <div className="sum-row">
                <span className="muted">使用的模型</span>
                <div>
                  {(["interviewer", "judge", "reporter"] as const).map(
                    (key) => (
                      <p className="small" key={key}>
                        {
                          {
                            interviewer: "面试官",
                            judge: "单轮评估",
                            reporter: "报告",
                          }[key]
                        }
                        ：{models.data?.resolved[key]?.model || "尚未配置"}
                      </p>
                    ),
                  )}
                </div>
                <Link
                  className="link-btn"
                  href={`/settings?tab=models&returnTo=${encodeURIComponent("/interviews/new?step=4")}`}
                >
                  去设置
                </Link>
              </div>
              <div className="mt16">
                <h3>本场考察范围</h3>
                <p className="muted mt8" style={{ whiteSpace: "pre-wrap" }}>
                  {draft.summary ||
                    "将围绕岗位知识、个人经历、逻辑、沟通与岗位动机展开。"}
                </p>
                <div className="skill-tags mt12">
                  {draft.skills.map((skill) => (
                    <span className="tag" key={skill}>
                      {skill}
                    </span>
                  ))}
                </div>
              </div>
              <JobDescription
                text={
                  draft.source === "jd"
                    ? draft.jd_text
                    : selectedPosition?.default_jd
                }
              />
              {draft.resume_id &&
                selectedResume?.parse_status !== "confirmed" && (
                  <div className="alert alert-warning mt16">
                    <div className="grow">
                      {selectedResume?.parse_status === "parsing"
                        ? "简历解析中，完成后请核对内容。"
                        : "所选简历需要先核对确认。"}
                    </div>
                    {selectedResume?.parse_status === "parsed" && (
                      <Link
                        className="btn btn-outline btn-sm"
                        href={`/resumes/${selectedResume.id}?returnTo=${encodeURIComponent("/interviews/new?step=4")}`}
                      >
                        核对简历
                      </Link>
                    )}
                  </div>
                )}
              <p className="hint mt24">
                AI
                面试官会根据实际回答继续追问。结束后按考察证据生成反馈，未考察的能力不会记零分。
              </p>
            </>
          )}
          <div className="mt16">
            <ErrorMessage error={error || positions.error || resumes.error} />
          </div>
        </div>
        <div className="wizard-footer">
          <div>
            {step > 1 && (
              <button className="btn btn-outline" onClick={() => go(step - 1)}>
                <ArrowLeft size={15} />
                上一步
              </button>
            )}
          </div>
          {step < 4 ? (
            <button className="btn btn-primary" disabled={busy} onClick={next}>
              {busy ? "正在处理…" : "下一步"}
              <ArrowRight size={15} />
            </button>
          ) : (
            <button
              className="btn btn-primary btn-lg"
              disabled={busy}
              onClick={create}
            >
              {busy ? "正在创建…" : "开始面试"}
              <ArrowRight size={16} />
            </button>
          )}
        </div>
      </div>
      <Modal
        open={modelDialog}
        onOpenChange={setModelDialog}
        title="先配置可用模型"
        description="面试官、单轮评估和报告需要可用的模型。请在设置中添加模型并测试连接，然后保存任务分配。"
      >
        <Link
          className="btn btn-primary"
          href={`/settings?tab=models&returnTo=${encodeURIComponent("/interviews/new?step=4")}`}
        >
          去模型设置
        </Link>
      </Modal>
      <Modal
        open={!!active && !confirmEnd}
        onOpenChange={(open) => !open && setActive(null)}
        title="已有一场面试尚未结束"
        description="你可以继续这场面试，或者结束后创建新的面试。"
      >
        <p>
          {active?.position_name} · {active && typeLabels[active.type]}
        </p>
        <div className="row end mt24">
          <button
            className="btn btn-danger-outline"
            onClick={() => setConfirmEnd(true)}
          >
            {active?.started_at ? "结束那一场" : "放弃那一场"}
          </button>
          <Link className="btn btn-primary" href={`/room/${active?.id}`}>
            继续面试
          </Link>
        </div>
      </Modal>
      <ConfirmModal
        open={confirmEnd}
        onOpenChange={setConfirmEnd}
        title={active?.started_at ? "结束上一场面试？" : "放弃上一场面试？"}
        description={
          active?.started_at
            ? "只保留已提交回答，并按已完成内容生成反馈。"
            : "未开始的面试将取消，可以重新创建。"
        }
        confirmText={active?.started_at ? "结束面试" : "放弃面试"}
        onConfirm={endActive}
        busy={busy}
        error={error}
      />
    </div>
  );
}
