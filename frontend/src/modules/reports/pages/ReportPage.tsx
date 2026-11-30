"use client";
import {
  createInterview,
  getInterview,
  getTranscript,
  reviseAnswer,
} from "@/modules/interviews/api";
import { listModelConfigs } from "@/modules/model_config/api";
import {
  createFeedback,
  getReport,
  listReportSnapshots,
  retryReport,
} from "@/modules/reports/api";
import {
  LatencyMetrics,
  SpeechMetrics,
} from "@/modules/reports/components/ReportMetrics";

import type { Turn } from "@/modules/interviews/types";
import { endLabels, typeLabels } from "@/modules/interviews/types";
import { PracticeFeedback } from "@/modules/reports/components/PracticeFeedback";
import type { Report } from "@/modules/reports/types";
import { dimensionLabels, scopeLabels } from "@/modules/reports/types";
import {
  ConfirmModal,
  ErrorMessage,
  Loading,
  Modal,
} from "@/shared/components/ui";
import { displayDate, displayDuration } from "@/shared/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronDown,
  ClipboardList,
  MessageSquare,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

const AbilityChart = dynamic(
  () =>
    import("@/modules/reports/components/Charts").then((m) => m.AbilityChart),
  { ssr: false },
);
const statusLabel: Record<string, string> = {
  assessed: "已评估",
  insufficient_evidence: "证据不足",
  not_assessed: "本场未考察",
};

function isSystemNotice(turn: Turn) {
  return turn.kind === "no_input" || turn.source === "system_timeout";
}

export function ReportPage({ id }: { id: string }) {
  const router = useRouter();
  const client = useQueryClient();
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [retryOpen, setRetryOpen] = useState(false);
  const [retryModel, setRetryModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [feedback, setFeedback] = useState<{
    type: "report" | "question";
    target: string;
  } | null>(null);
  const [feedbackReason, setFeedbackReason] = useState("");
  const [comment, setComment] = useState("");
  const [feedbackDone, setFeedbackDone] = useState(false);
  const [practiceMinutes, setPracticeMinutes] = useState<5 | 10>(5);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [selectedSnapshot, setSelectedSnapshot] = useState<Report | null>(null);
  const [correction, setCorrection] = useState<Turn | null>(null);
  const [correctedText, setCorrectedText] = useState("");
  const interview = useQuery({
    queryKey: ["interviews", id],
    queryFn: () => getInterview(id),
  });
  const report = useQuery({
    queryKey: ["report", id],
    queryFn: () => getReport(id),
    refetchInterval: (query) =>
      query.state.data?.status === "generating" ? 3000 : false,
  });
  const transcript = useQuery({
    queryKey: ["transcript", id],
    queryFn: () => getTranscript(id),
  });
  const providers = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
    enabled: retryOpen,
  });
  const snapshots = useQuery({
    queryKey: ["report-snapshots", id, report.data?.revision],
    queryFn: () => listReportSnapshots(id, {}),
    enabled: historyOpen,
  });
  const data = selectedSnapshot || report.data;
  const focused = data?.session_kind === "focused_practice";
  const outcomeLabels: Record<string, string> = {
    achieved: "达到目标",
    needs_practice: "仍需练习",
    insufficient_evidence: "证据不足",
  };
  async function startPractice(index: number) {
    if (!interview.data || !data) return;
    setBusy(true);
    setError(null);
    try {
      if (!interview.data.job_target_id)
        throw new Error("原面试缺少岗位目标，无法创建专项练习");
      const created = await createInterview({
        job_target_id: interview.data.job_target_id,
        resume_id: interview.data.resume_id,
        recruitment_stage: interview.data.recruitment_stage,
        type: interview.data.type,
        difficulty: interview.data.difficulty,
        persona: interview.data.persona,
        answer_mode: interview.data.answer_mode,
        voice: interview.data.voice,
        duration_min: practiceMinutes,
        session_kind: "focused_practice",
        source_report_id: data.id,
        practice_target_index: index,
        experience_mode: "practice",
      });
      router.push(`/room/${created.id}`);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  async function saveCorrection() {
    if (!correction || !correctedText.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await reviseAnswer(id, correction.id, {
        base_revision: correction.revision || 1,
        content: correctedText.trim(),
        reason: "会后核对转写",
        source: "user_correction",
      });
      setCorrection(null);
      setSelectedSnapshot(null);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["report", id] }),
        client.invalidateQueries({ queryKey: ["transcript", id] }),
        client.invalidateQueries({ queryKey: ["report-snapshots", id] }),
      ]);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  function questionTurnId(topicId: string) {
    return (
      transcript.data?.items.find(
        (turn) => turn.topic_id === topicId && turn.role === "interviewer",
      )?.id || ""
    );
  }
  async function retry() {
    setBusy(true);
    setError(null);
    try {
      await retryReport(id, retryModel ? { model_config_id: retryModel } : {});
      setRetryOpen(false);
      await client.invalidateQueries({ queryKey: ["report", id] });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function rate(
    targetType: "report" | "question",
    targetId: string,
    useful: boolean,
  ) {
    setError(null);
    if (!useful) {
      setFeedback({ type: targetType, target: targetId });
      setFeedbackReason("");
      setComment("");
      return;
    }
    try {
      await createFeedback({
        target_type: targetType,
        target_id: targetId,
        rating: "useful",
        comment: "",
      });
      setFeedbackDone(true);
    } catch (e) {
      setError(e);
    }
  }
  async function submitFeedback() {
    if (!feedback) return;
    setBusy(true);
    try {
      await createFeedback({
        target_type: feedback.type,
        target_id: feedback.target,
        rating: "not_useful",
        comment: [feedbackReason, comment]
          .filter(Boolean)
          .join("：")
          .slice(0, 500),
      });
      setFeedback(null);
      setFeedbackDone(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  function jump(turnId: string) {
    const target = document.getElementById(`answer-${turnId}`);
    if (target) {
      const details = target.closest("details");
      if (details) details.open = true;
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      history.replaceState(null, "", `#answer-${turnId}`);
      target.classList.add("flash");
      setTimeout(() => target.classList.remove("flash"), 1800);
    }
  }
  const lowest = data?.question_reviews
    .filter((q) => q.score !== null)
    .sort((a, b) => a.score! - b.score!)[0]?.topic_id;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{focused ? "专项反馈" : "评估报告"}</h1>
          <p>
            {interview.data?.position_name} ·{" "}
            {typeLabels[interview.data?.type || "general"]} ·{" "}
            {displayDate(interview.data?.created_at)} ·{" "}
            {displayDuration(interview.data?.elapsed_ms)}
          </p>
        </div>
        <button
          className="btn btn-outline"
          onClick={() => setTranscriptOpen(true)}
        >
          <MessageSquare size={16} />
          查看完整对话
        </button>
      </div>
      <div className="row mb16">
        <span className="badge badge-outline">AI 生成，仅供参考</span>
        {data?.report_scope && (
          <span className="badge badge-primary">
            {focused ? "专项反馈" : scopeLabels[data.report_scope]}
          </span>
        )}
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => setHistoryOpen(true)}
        >
          查看报告版本
        </button>
        {selectedSnapshot && (
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setSelectedSnapshot(null)}
          >
            返回最新报告
          </button>
        )}
      </div>
      <ErrorMessage
        error={report.error || interview.error || error}
        retry={() => report.refetch()}
      />
      {report.isPending ? (
        <Loading text="正在读取报告…" />
      ) : data?.status === "generating" ? (
        <section className="card card-pad">
          <div className="row g12">
            <ClipboardList size={24} className="muted" />
            <div>
              <h2>正在生成评估报告</h2>
              <p className="muted mt4">
                正在逐题核对证据 {data.progress?.done || 0} /{" "}
                {data.progress?.total || "—"}，通常需要 1 分钟。
              </p>
            </div>
          </div>
          <div className="bar mt24">
            <span
              style={{
                width: `${Math.max(5, ((data.progress?.done || 0) / Math.max(1, data.progress?.total || 1)) * 100)}%`,
                background: "var(--primary)",
              }}
            />
          </div>
          <div className="skeleton-line" />
          <div className="skeleton-line short" />
          <p className="small muted">
            已提交的对话已保存。你可以先查看完整对话，或稍后从历史记录回来。
          </p>
        </section>
      ) : data?.status === "failed" ? (
        <section className="card card-pad">
          <h2>报告暂时无法生成</h2>
          <p className="muted mt8">
            {data.error_message || "模型服务返回了错误，请重试或调整报告模型。"}
          </p>
          {data.request_id && (
            <p className="hint mt8">请求编号：{data.request_id}</p>
          )}
          <p className="small muted mt16">
            报告根据已提交的问答生成，不需要配置 Embedding（向量模型）。
            请先在模型设置里测试报告使用的模型；它需要能返回有效的结构化
            JSON，只有流式输出可用还不足以完成报告。
          </p>
          <p className="hint mt8">
            检查服务地址、模型名、密钥权限及超时后，可以重新生成；也可以在重试时选择另一个测试通过的模型。
            已提交对话和可用录音可以继续查看。
          </p>
          <div className="row wrap mt24">
            <button
              className="btn btn-primary"
              onClick={() => setRetryOpen(true)}
            >
              重新生成
            </button>
            <Link
              className="btn btn-outline"
              href={`/settings?tab=models&returnTo=${encodeURIComponent(`/interviews/${id}/report`)}`}
            >
              调整模型
            </Link>
            <button
              className="btn btn-outline"
              onClick={() => setTranscriptOpen(true)}
            >
              查看完整对话
            </button>
          </div>
        </section>
      ) : (
        data?.status === "ready" && (
          <div className="report-layout">
            <div>
              <section id="overview" className="card card-pad">
                <div className="row between start">
                  <div>
                    <h2>本次反馈</h2>
                    {data.report_scope === "full" &&
                    data.overall_score !== null ? (
                      <div className="report-score mt16">
                        {data.overall_score}
                        <small> 分 · {data.grade} 级</small>
                      </div>
                    ) : (
                      <h3 className="mt16">
                        {focused
                          ? outcomeLabels[
                              data.practice_outcome || "insufficient_evidence"
                            ]
                          : data.report_scope === "brief"
                            ? "本次没有足够内容支持评分"
                            : "按已完成的考察内容提供反馈"}
                      </h3>
                    )}
                    <p className="muted mt16" style={{ lineHeight: 1.8 }}>
                      {data.summary}
                    </p>
                    <p className="hint mt8">
                      结束原因：
                      {data.end_reason
                        ? data.end_reason === "practice_completed"
                          ? "专项练习完成"
                          : endLabels[data.end_reason] || data.end_reason
                        : "未记录"}
                    </p>
                  </div>
                  <CheckCircle2 size={22} className="ok" />
                </div>
                {data.report_scope === "full" &&
                  data.dimensions.every((d) => d.score !== null) && (
                    <AbilityChart
                      data={data.dimensions.map((d) => ({
                        label: dimensionLabels[d.key] || d.label,
                        score: d.score!,
                      }))}
                    />
                  )}
                {!focused && (
                  <div className="report-metrics mt24">
                    <div className="coverage-metric">
                      <p className="small muted">核心点证据覆盖</p>
                      <b className="coverage-number">
                        {Math.round((data.coverage?.ratio || 0) * 100)}%
                      </b>
                      <p className="hint">
                        {data.coverage?.sufficient_point_count || 0} /{" "}
                        {data.coverage?.required_point_count || 0} 个核心点
                      </p>
                    </div>
                    <div className="coverage-metric">
                      <p className="small muted">可评独立话题</p>
                      <b className="coverage-number">
                        {data.coverage?.assessable_topic_count || 0}
                      </b>
                      <p className="hint">
                        完整结构要求 {data.coverage?.min_topic_count || 0} 个
                      </p>
                    </div>
                    <div className="coverage-metric">
                      <p className="small muted">必要深挖</p>
                      <b className="coverage-number" style={{ fontSize: 19 }}>
                        {data.coverage?.required_depth_satisfied
                          ? "已获得证据"
                          : "尚未完成"}
                      </b>
                      <p className="hint">针对性追问及可判断回答</p>
                    </div>
                  </div>
                )}
                {focused && (
                  <>
                    <p className="hint mt16">
                      本次只评价选定的练习目标，不计入完整面试总分趋势。
                    </p>
                    <PracticeFeedback
                      target={data.practice_target}
                      assessments={data.coverage?.practice_assessments}
                      onEvidence={jump}
                    />
                  </>
                )}
                {!!data.coverage?.unresolved?.length && (
                  <div className="mt16">
                    <p className="small muted mb8">本次仍有考察缺口</p>
                    <div className="coverage-list">
                      {data.coverage.unresolved.map((gap, index) => (
                        <span key={index} className="badge badge-warning">
                          {dimensionLabels[gap.dimension] || gap.dimension} ·{" "}
                          {gap.reason === "not_asked" ? "未考察" : "证据不足"}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </section>
              <section id="dimensions" className="card section-space">
                <div className="card-head">
                  <h2>维度评分</h2>
                  <span className="hint">缺少证据的维度保留空分数</span>
                </div>
                <div className="card-body">
                  {data.dimensions.map((d) => (
                    <div className="dimension-card" key={d.key}>
                      <div className="row between">
                        <h3>{dimensionLabels[d.key] || d.label}</h3>
                        <span
                          className={
                            d.score !== null ? "strong" : "muted small"
                          }
                        >
                          {d.assessment_status === "assessed" &&
                          d.score !== null
                            ? `${Math.round(d.score)} 分`
                            : statusLabel[d.assessment_status]}
                        </span>
                      </div>
                      {d.assessment_status === "assessed" &&
                        d.score !== null && (
                          <div className="bar mt8">
                            <span
                              style={{
                                width: `${d.score}%`,
                                background: "var(--primary)",
                              }}
                            />
                          </div>
                        )}
                      <p className="small muted mt12">
                        {d.comment ||
                          (d.assessment_status === "not_assessed"
                            ? "本场尚未问到相关能力，不推断为零分。"
                            : "现有回答不足以对整项能力作判断。")}
                      </p>
                      {d.evidence.map((e, index) => (
                        <a
                          className="evidence-quote"
                          href={`#answer-${e.turn_id}`}
                          key={index}
                          onClick={(event) => {
                            event.preventDefault();
                            jump(e.turn_id);
                          }}
                        >
                          「{e.quote}」
                          {e.reason && <p className="hint mt4">{e.reason}</p>}
                          <span
                            className="small"
                            style={{ color: "var(--primary)" }}
                          >
                            查看对应回答 →
                          </span>
                        </a>
                      ))}
                    </div>
                  ))}
                </div>
              </section>
              {!!(data.strengths.length || data.improvements.length) && (
                <section id="findings" className="card section-space">
                  <div className="card-head">
                    <h2>优势与待改进</h2>
                  </div>
                  <div className="card-body grid2">
                    {[
                      { title: "做得好的地方", values: data.strengths },
                      { title: "优先改进", values: data.improvements },
                    ].map((block) => (
                      <div key={block.title}>
                        <h3>{block.title}</h3>
                        {block.values.length ? (
                          block.values.map((value, index) => {
                            const source = data.question_reviews
                              .flatMap((review) => review.answers)
                              .find(
                                (turn) =>
                                  value.evidence_turn_ids.includes(turn.id) &&
                                  turn.topic_id === value.topic_id &&
                                  turn.role === "candidate" &&
                                  !isSystemNotice(turn) &&
                                  value.quote.length > 0 &&
                                  turn.content.includes(value.quote),
                              );
                            return (
                              <div className="mt12" key={index}>
                                <p className="small muted mt4">{value.text}</p>
                                {source && (
                                  <a
                                    className="evidence-quote"
                                    href={`#answer-${source.id}`}
                                    onClick={(event) => {
                                      event.preventDefault();
                                      jump(source.id);
                                    }}
                                  >
                                    「{value.quote}」
                                  </a>
                                )}
                              </div>
                            );
                          })
                        ) : (
                          <p className="small muted mt12">
                            本次依据不足，暂不添加结论。
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </section>
              )}
              <section id="reviews" className="section-space">
                <div className="row between">
                  <h2>逐题复盘</h2>
                  <span className="hint">同一主问题与追问归为一个话题</span>
                </div>
                {data.question_reviews.map((review, index) => (
                  <details
                    className="review-item"
                    key={review.topic_id}
                    id={`topic-${review.topic_id}`}
                    open={
                      review.topic_id === lowest ||
                      data.question_reviews.length === 1
                    }
                  >
                    <summary>
                      <ChevronDown size={16} />
                      <span className="grow">
                        Q{index + 1} · {review.title || review.question}
                      </span>
                      <span className="small">
                        {review.score !== null
                          ? `${Math.round(review.score)} 分`
                          : "证据不足"}
                      </span>
                    </summary>
                    <div className="review-body">
                      <p className="mt16">
                        <b>问题：</b>
                        {review.question}
                      </p>
                      {review.answers.map((answer) => {
                        const source = answer;
                        return (
                          <div
                            className="answer-quote"
                            id={`answer-${answer.id}`}
                            key={answer.id}
                          >
                            <p className="small muted mb8">
                              {isSystemNotice(source) ? "系统提示" : "我的回答"}
                              {` · 版本 ${source.revision || 1}`}
                              {!isSystemNotice(source) &&
                              source.input_mode === "voice"
                                ? " · 语音转写"
                                : ""}
                            </p>
                            <p>{source.content}</p>
                            {!isSystemNotice(source) && source.audio_url && (
                              <audio
                                controls
                                preload="none"
                                src={source.audio_url}
                                aria-label="回放这段回答"
                              />
                            )}
                          </div>
                        );
                      })}
                      {(review.artifacts || []).map((artifact) => (
                        <details
                          className="mt16"
                          key={String(artifact.artifact_id)}
                        >
                          <summary>
                            现场任务提交 · 版本 {String(artifact.revision)}
                          </summary>
                          <p className="hint mt8">
                            以下为候选人提交。代码未执行，验证计划表示提出的办法。
                          </p>
                          {typeof artifact.code === "string" && (
                            <pre
                              className="rewrite"
                              style={{
                                whiteSpace: "pre-wrap",
                                overflowWrap: "anywhere",
                              }}
                            >
                              {artifact.code}
                            </pre>
                          )}
                          {typeof artifact.explanation === "string" && (
                            <p className="mt8">
                              分析说明：{artifact.explanation}
                            </p>
                          )}
                          {typeof artifact.verification_plan === "string" && (
                            <p className="mt8">
                              拟定验证：{artifact.verification_plan}
                            </p>
                          )}
                        </details>
                      ))}
                      {(review.artifact_evidence || []).map(
                        (evidence, index) => {
                          const locator = evidence.locator as
                            | { line_start?: number; line_end?: number }
                            | undefined;
                          return (
                            <blockquote className="evidence-quote" key={index}>
                              <p className="hint">
                                代码证据 · 提交版本 {String(evidence.revision)}{" "}
                                · 第 {locator?.line_start}–{locator?.line_end}{" "}
                                行
                              </p>
                              <pre
                                style={{
                                  whiteSpace: "pre-wrap",
                                  overflowWrap: "anywhere",
                                }}
                              >
                                {String(evidence.quote || "")}
                              </pre>
                            </blockquote>
                          );
                        },
                      )}
                      <div className="review-facts">
                        <div>
                          <h3 className="ok">亮点</h3>
                          {review.highlights.length ? (
                            <ul className="small">
                              {review.highlights.map((v, i) => (
                                <li key={i}>{v}</li>
                              ))}
                            </ul>
                          ) : (
                            <p className="small muted mt8">暂无足够证据。</p>
                          )}
                        </div>
                        <div>
                          <h3 className="warn">可改进的地方</h3>
                          {review.issues.length ? (
                            <ul className="small">
                              {review.issues.map((v, i) => (
                                <li key={i}>{v}</li>
                              ))}
                            </ul>
                          ) : (
                            <p className="small muted mt8">暂无明确问题。</p>
                          )}
                        </div>
                      </div>
                      {review.key_points.length > 0 && (
                        <div className="mt16">
                          <h3>参考答题要点</h3>
                          <ul className="small mt8">
                            {review.key_points.map((v, i) => (
                              <li key={i}>{v}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {review.rewrite_example && (
                        <div className="mt16">
                          <h3>表达整理示例</h3>
                          <p className="hint mt4">
                            {review.rewrite_note ||
                              "仅使用已提供事实，待补充内容需要你填写真实信息。"}
                          </p>
                          <div className="rewrite">
                            {review.rewrite_example}
                          </div>
                          {(review.rewrite_segments || []).map(
                            (segment, index) => {
                              const refs = Array.isArray(segment.source_refs)
                                ? (segment.source_refs as {
                                    turn_id: string;
                                    revision: number;
                                    quote: string;
                                  }[])
                                : [];
                              return (
                                <details className="mt8" key={index}>
                                  <summary className="small">
                                    第 {index + 1} 句依据
                                  </summary>
                                  {refs.map((reference, sourceIndex) => (
                                    <div
                                      className="evidence-quote"
                                      key={sourceIndex}
                                    >
                                      <p className="small">
                                        「{reference.quote}」
                                      </p>
                                      <button
                                        className="link-btn small"
                                        onClick={() => jump(reference.turn_id)}
                                      >
                                        查看回答 · 版本 {reference.revision}
                                      </button>
                                    </div>
                                  ))}
                                </details>
                              );
                            },
                          )}
                        </div>
                      )}
                      {Object.keys(review.question_depths || {}).length > 0 && (
                        <p className="hint mt12">
                          本题实际考察深度：
                          {Array.from(
                            new Set(
                              Object.values(review.question_depths || {}).map(
                                (record) => {
                                  const depth = String(
                                    (record as { actual_depth?: string })
                                      .actual_depth || "unknown",
                                  );
                                  return (
                                    (
                                      {
                                        concept: "概念理解",
                                        application: "实际应用",
                                        tradeoff: "方案取舍",
                                        boundary: "边界与验证",
                                        unknown: "未记录",
                                      } as Record<string, string>
                                    )[depth] || depth
                                  );
                                },
                              ),
                            ),
                          ).join("、")}
                        </p>
                      )}
                      <div className="row wrap mt16">
                        <span className="hint">这道题的点评准确吗？</span>
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() =>
                            rate(
                              "question",
                              questionTurnId(review.topic_id),
                              true,
                            )
                          }
                        >
                          准确
                        </button>
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() =>
                            rate(
                              "question",
                              questionTurnId(review.topic_id),
                              false,
                            )
                          }
                        >
                          不准确
                        </button>
                      </div>
                    </div>
                  </details>
                ))}
                {!data.question_reviews.length && (
                  <p className="muted mt16">
                    本次没有可评价的具体话题，完整对话仍可查看。
                  </p>
                )}
              </section>
              {data.speech_metrics && (
                <section id="speech" className="card section-space">
                  <div className="card-head">
                    <h2>表达分析</h2>
                  </div>
                  <div className="card-body">
                    <SpeechMetrics metrics={data.speech_metrics} />
                  </div>
                </section>
              )}
              {data.latency_metrics && (
                <LatencyMetrics metrics={data.latency_metrics} />
              )}
              <section id="next" className="section-space">
                <h2>下一步练习</h2>
                <div className="row wrap mt12">
                  <label htmlFor="practice-minutes" className="small">
                    专项复练时长
                  </label>
                  <select
                    id="practice-minutes"
                    className="select"
                    style={{ width: "auto" }}
                    value={practiceMinutes}
                    onChange={(event) =>
                      setPracticeMinutes(Number(event.target.value) as 5 | 10)
                    }
                  >
                    <option value={5}>5 分钟</option>
                    <option value={10}>10 分钟</option>
                  </select>
                </div>
                {data.next_steps.map((step, index) => (
                  <article className="exercise-card" key={index}>
                    <div className="row">
                      <span className="avatar">{index + 1}</span>
                      <h3>{step.gap}</h3>
                      <span className="badge badge-outline">
                        {step.kind === "coverage_gap" ? "补充考察" : "改进练习"}
                      </span>
                    </div>
                    {step.evidence_turn_ids.length > 0 && (
                      <div className="exercise-label">
                        关联回答：
                        {step.evidence_turn_ids.map((turnId, i) => (
                          <button
                            key={turnId}
                            className="link-btn small"
                            style={{ marginRight: 8 }}
                            onClick={() => jump(turnId)}
                          >
                            回答 {i + 1}
                          </button>
                        ))}
                      </div>
                    )}
                    <p className="exercise-label">练习动作</p>
                    <p>{step.exercise}</p>
                    <p className="exercise-label">完成标准</p>
                    <ul className="small">
                      {step.success_criteria.map((criteria, i) => (
                        <li key={i}>{criteria}</li>
                      ))}
                    </ul>
                    <button
                      className="btn btn-primary btn-sm mt16"
                      disabled={busy || !!selectedSnapshot}
                      onClick={() => startPractice(index)}
                    >
                      重练这一项
                    </button>
                  </article>
                ))}
                <div className="row wrap mt24">
                  <Link
                    className="btn btn-primary"
                    href={`/interviews/new?repeat=${id}&step=4`}
                  >
                    按相同设置再来一场
                  </Link>
                  <Link className="btn btn-outline" href="/interviews">
                    返回历史
                  </Link>
                </div>
              </section>
              <section className="card card-pad section-space">
                <div className="row between wrap">
                  <div>
                    <h3>这份报告有帮助吗？</h3>
                    <p className="hint mt4">
                      反馈会保存在本机，帮助你记录报告问题。
                    </p>
                  </div>
                  <div className="feedback-buttons">
                    <button
                      className="btn btn-outline btn-sm"
                      onClick={() => rate("report", data.id || id, true)}
                    >
                      <ThumbsUp size={15} />
                      有用
                    </button>
                    <button
                      className="btn btn-outline btn-sm"
                      onClick={() => rate("report", data.id || id, false)}
                    >
                      <ThumbsDown size={15} />
                      没用
                    </button>
                  </div>
                </div>
                {feedbackDone && (
                  <p className="save-status mt12" role="status">
                    反馈已保存。
                  </p>
                )}
              </section>
              <p className="hint mt16">
                量表 {data.rubric_version} · 考察清单{" "}
                {data.assessment_plan_version} · 报告修订 {data.revision} · 评估{" "}
                {data.evaluator_version}
              </p>
            </div>
            <nav className="report-toc" aria-label="报告目录">
              {[
                { id: "overview", label: "本次反馈" },
                { id: "dimensions", label: "维度评分" },
                { id: "findings", label: "优势与待改进" },
                { id: "reviews", label: "逐题复盘" },
                { id: "speech", label: "表达分析" },
                { id: "next", label: "下一步练习" },
              ].map((section) => (
                <a key={section.id} href={`#${section.id}`}>
                  {section.label}
                </a>
              ))}
            </nav>
          </div>
        )
      )}
      <Modal
        open={transcriptOpen}
        onOpenChange={setTranscriptOpen}
        title="完整对话"
        description="这里只展示已提交的回答；未提交草稿不保存。"
        wide
      >
        <div className="transcript-scroll">
          {transcript.isPending ? (
            <Loading />
          ) : (
            <>
              <ErrorMessage
                error={transcript.error}
                retry={() => transcript.refetch()}
              />
              {transcript.data?.items.map((turn) => (
                <div className="transcript-item" key={turn.id}>
                  <b
                    className={
                      isSystemNotice(turn)
                        ? "muted"
                        : turn.role === "interviewer"
                          ? ""
                          : "ok"
                    }
                  >
                    {isSystemNotice(turn)
                      ? "系统提示"
                      : turn.role === "interviewer"
                        ? "AI 面试官"
                        : "我"}
                  </b>
                  <span className="hint" style={{ marginLeft: 8 }}>
                    {displayDate(turn.created_at, true)}
                  </span>
                  <p>{turn.content}</p>
                  {turn.role === "candidate" && turn.kind === "answer" && (
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        setCorrection(turn);
                        setCorrectedText(turn.content);
                      }}
                    >
                      核对转写 · 版本 {turn.revision || 1}
                    </button>
                  )}
                  {!isSystemNotice(turn) && turn.audio_url && (
                    <audio
                      controls
                      preload="none"
                      src={turn.audio_url}
                      aria-label="回放回答录音"
                    />
                  )}
                </div>
              ))}
              {!transcript.data?.items.length && (
                <p className="muted">这场面试还没有已提交的对话。</p>
              )}
            </>
          )}
        </div>
      </Modal>
      <Modal
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        title="报告版本"
        description="每个版本保留当时使用的回答和评价，查看旧版本不会改变最新报告。"
      >
        <ErrorMessage
          error={snapshots.error}
          retry={() => snapshots.refetch()}
        />
        {snapshots.isPending ? (
          <Loading />
        ) : (
          snapshots.data?.items.map((entry) => (
            <button
              key={entry.revision}
              className="btn btn-outline mt8"
              onClick={() => {
                setSelectedSnapshot(entry.report);
                setHistoryOpen(false);
              }}
            >
              版本 {entry.revision} · {displayDate(entry.created_at, true)}
            </button>
          ))
        )}
        {!snapshots.isPending && !snapshots.data?.items.length && (
          <p className="muted">这份历史报告尚无已保存的版本快照。</p>
        )}
      </Modal>
      <Modal
        open={!!correction}
        onOpenChange={(open) => !open && setCorrection(null)}
        title="核对转写"
        description="请按录音核对文字。新的观点或补写完整答案请通过专项复练提交；保存后会重新评估受影响的话题，并保留旧报告。"
      >
        {correction?.audio_url && (
          <audio controls preload="none" src={correction.audio_url} />
        )}
        <label className="label mt12" htmlFor="correct-answer">
          核对后的回答
        </label>
        <textarea
          id="correct-answer"
          className="textarea"
          rows={7}
          maxLength={12000}
          value={correctedText}
          onChange={(event) => setCorrectedText(event.target.value)}
        />
        <ErrorMessage error={error} />
        <button
          className="btn btn-primary mt16"
          disabled={busy || !correctedText.trim()}
          onClick={saveCorrection}
        >
          保存更正并更新报告
        </button>
      </Modal>
      <ConfirmModal
        open={retryOpen}
        onOpenChange={setRetryOpen}
        title="重新生成报告？"
        description="会使用同一份面试输入和已提交对话，再次调用你配置的报告模型。"
        confirmText="重新生成报告"
        onConfirm={retry}
        busy={busy}
        error={error}
      >
        <div className="field">
          <label className="label" htmlFor="retry-model">
            报告模型
          </label>
          <select
            id="retry-model"
            className="select"
            value={retryModel}
            onChange={(e) => setRetryModel(e.target.value)}
          >
            <option value="">沿用本场模型</option>
            {providers.data?.items.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} · {p.model} ·{" "}
                {p.last_test?.ok && p.last_test.supports_json
                  ? "JSON 测试通过"
                  : p.last_test?.ok
                    ? "JSON 测试未通过"
                    : "尚未测试通过"}
              </option>
            ))}
          </select>
          <span className="hint">
            选择能输出有效 JSON
            的报告模型。更换模型会重新评估同一份已提交对话，不需要向量模型。
          </span>
        </div>
        <ErrorMessage
          error={providers.error}
          retry={() => providers.refetch()}
        />
      </ConfirmModal>
      <Modal
        open={!!feedback}
        onOpenChange={(open) => !open && setFeedback(null)}
        title="反馈原因"
        description="选择最接近的原因，也可以补充你的看法。"
      >
        <div className="feedback-reasons">
          {[
            "技术判断不准确",
            "转写有误",
            "追问没有新增内容",
            "建议无法执行",
            "引用的原话不对",
            "参考要点有误",
            "其他",
          ].map((reason) => (
            <label key={reason}>
              <input
                type="radio"
                name="feedback-reason"
                checked={feedbackReason === reason}
                onChange={() => setFeedbackReason(reason)}
              />
              {reason}
            </label>
          ))}
        </div>
        <div className="field mt16">
          <label className="label" htmlFor="feedback-comment">
            补充说明（选填）
          </label>
          <textarea
            id="feedback-comment"
            className="textarea"
            rows={3}
            maxLength={450}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <span className="hint">{comment.length} / 450</span>
        </div>
        <ErrorMessage error={error} />
        <div className="row end">
          <button
            className="btn btn-primary"
            disabled={busy}
            onClick={submitFeedback}
          >
            保存反馈
          </button>
        </div>
      </Modal>
    </div>
  );
}
