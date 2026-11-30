"use client";
import { listQuestions } from "@/modules/knowledge/api";

import { deleteQuestion, updateQuestion } from "@/modules/knowledge/api";

import {
  GenerateQuestions,
  GenerationList,
} from "@/modules/knowledge/components/GenerateQuestions";
import { QuestionCard } from "@/modules/knowledge/components/QuestionCard";
import { QuestionEditor } from "@/modules/knowledge/components/QuestionEditor";
import {
  difficultyLabels,
  questionTypeLabels,
  statusLabels,
  type KnowledgeQuestion,
  type QuestionStatus,
} from "@/modules/knowledge/types";
import {
  ConfirmModal,
  Empty,
  ErrorMessage,
  Loading,
  Modal,
} from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Sparkles } from "lucide-react";
import { useState } from "react";

const PAGE_SIZE = 20;

export function QuestionsPanel({
  baseId,
  hasDocuments,
}: {
  baseId: string;
  hasDocuments: boolean;
}) {
  const client = useQueryClient();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<"draft" | "active" | "archived" | "">(
    "",
  );
  const [difficulty, setDifficulty] = useState<
    "junior" | "mid" | "senior" | ""
  >("");
  const [questionType, setQuestionType] = useState<
    "knowledge" | "scenario" | ""
  >("");
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<
    KnowledgeQuestion | null | undefined
  >();
  const [generating, setGenerating] = useState(false);
  const [activating, setActivating] = useState<KnowledgeQuestion>();
  const [reviewed, setReviewed] = useState(false);
  const [deleting, setDeleting] = useState<KnowledgeQuestion>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [actionError, setActionError] = useState<unknown>();
  const questions = useQuery({
    queryKey: [
      "knowledge-questions",
      baseId,
      query,
      status,
      difficulty,
      questionType,
      page,
    ],
    queryFn: () =>
      listQuestions(baseId, {
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        q: query || undefined,
        status: status || undefined,
        difficulty: difficulty || undefined,
        question_type: questionType || undefined,
      }),
  });
  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["knowledge-questions", baseId] }),
      client.invalidateQueries({ queryKey: ["knowledge-bases"] }),
    ]);
  }
  async function changeStatus(
    question: KnowledgeQuestion,
    nextStatus: QuestionStatus,
  ) {
    setBusy(true);
    setError(null);
    setActionError(null);
    try {
      await updateQuestion(question.id, {
        status: nextStatus,
        version: question.version,
      });
      setActivating(undefined);
      await refresh();
    } catch (failure) {
      if (nextStatus === "active") setActionError(failure);
      else setError(failure);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setActionError(null);
    try {
      await deleteQuestion(deleting.id);
      setDeleting(undefined);
      if (questions.data?.items.length === 1 && page > 0) setPage(page - 1);
      await refresh();
    } catch (failure) {
      setActionError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="row between wrap mb16">
        <div>
          <h2>面试题库</h2>
          <p className="small muted mt4">
            生成或编写题目，核对后启用。面试只使用已启用的题目。
          </p>
        </div>
        <div className="knowledge-actions">
          <button
            className="btn btn-outline btn-sm"
            onClick={() => setEditing(null)}
          >
            <Plus size={15} />
            手动新增
          </button>
          <button
            className="btn btn-primary btn-sm"
            onClick={() => setGenerating(true)}
            disabled={!hasDocuments}
          >
            <Sparkles size={15} />
            从资料生成
          </button>
        </div>
      </div>
      <GenerationList baseId={baseId} />
      <form
        className="knowledge-filter"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(q.trim());
          setPage(0);
        }}
      >
        <select
          className="select"
          aria-label="筛选题型"
          value={questionType}
          onChange={(e) => {
            setQuestionType(e.target.value as typeof questionType);
            setPage(0);
          }}
        >
          <option value="">全部题型</option>
          {Object.entries(questionTypeLabels).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          className="input"
          aria-label="搜索题目"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          maxLength={200}
          placeholder="搜索题目或答案"
        />
        <select
          className="select"
          aria-label="题目状态"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as typeof status);
            setPage(0);
          }}
        >
          <option value="">全部状态</option>
          {Object.entries(statusLabels).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <select
          className="select"
          aria-label="题目难度"
          value={difficulty}
          onChange={(e) => {
            setDifficulty(e.target.value as typeof difficulty);
            setPage(0);
          }}
        >
          <option value="">全部难度</option>
          {Object.entries(difficultyLabels).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <button className="btn btn-outline">搜索</button>
      </form>
      <ErrorMessage
        error={error || questions.error}
        retry={questions.error ? () => questions.refetch() : undefined}
      />
      {questions.isPending ? (
        <Loading />
      ) : questions.data?.items.length ? (
        <>
          {questions.data.items.map((question) => (
            <QuestionCard
              key={question.id}
              question={question}
              busy={busy}
              onEdit={() => setEditing(question)}
              onStatus={(next) => {
                if (next === "active") {
                  setReviewed(false);
                  setActionError(null);
                  setActivating(question);
                } else void changeStatus(question, next);
              }}
              onDelete={() => {
                setActionError(null);
                setDeleting(question);
              }}
            />
          ))}
          <div className="knowledge-pagination">
            <span className="small muted">
              共 {questions.data.total} 道 · 第 {page + 1} 页
            </span>
            <button
              className="btn btn-outline btn-sm"
              disabled={page === 0}
              onClick={() => setPage(page - 1)}
            >
              上一页
            </button>
            <button
              className="btn btn-outline btn-sm"
              disabled={(page + 1) * PAGE_SIZE >= questions.data.total}
              onClick={() => setPage(page + 1)}
            >
              下一页
            </button>
          </div>
        </>
      ) : (
        !questions.error && (
          <section className="card">
            <Empty
              title={
                query || status || difficulty || questionType
                  ? "没有符合条件的题目"
                  : "准备第一组面试题"
              }
              description={
                query || status || difficulty || questionType
                  ? "可以调整关键词、状态或难度。"
                  : "从已上传资料生成草稿，也可以手动编写题目。"
              }
            />
          </section>
        )
      )}
      {editing !== undefined && (
        <QuestionEditor
          baseId={baseId}
          existing={editing || undefined}
          onClose={() => setEditing(undefined)}
          onSaved={() => {
            setEditing(undefined);
            void refresh();
          }}
        />
      )}
      {generating && (
        <GenerateQuestions
          baseId={baseId}
          onClose={() => setGenerating(false)}
          onCreated={() => {
            setGenerating(false);
            void client.invalidateQueries({
              queryKey: ["knowledge-generations", baseId],
            });
          }}
        />
      )}
      {activating && (
        <Modal
          open
          wide
          onOpenChange={(open) => !open && !busy && setActivating(undefined)}
          title="审核并启用题目"
          description="确认题目和参考内容适合用于面试，启用后可被选入新面试。"
        >
          <div className="knowledge-form">
            <h3>{activating.question}</h3>
            <div className="knowledge-preview">
              <h3>参考答案</h3>
              <p className="knowledge-content mt8">
                {activating.reference_answer || "尚未填写"}
              </p>
              <h3 className="mt16">答案要点</h3>
              <ul>
                {activating.key_points.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
              <h3 className="mt16">评分标准</h3>
              <ul>
                {activating.scoring_rubric.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
              <h3 className="mt16">资料依据</h3>
              {activating.source_refs.length ? (
                activating.source_refs.map((item, i) => (
                  <p key={i} className="knowledge-content small mt8">
                    {item.quote}
                  </p>
                ))
              ) : (
                <p className="small muted">原创题，未关联资料引用。</p>
              )}
            </div>
            <label className="knowledge-check">
              <input
                type="checkbox"
                checked={reviewed}
                onChange={(e) => setReviewed(e.target.checked)}
              />
              我已核对答案、评分标准、适用条件和资料依据。
            </label>
            <ErrorMessage error={actionError} />
            <div className="row end">
              <button
                className="btn btn-outline"
                onClick={() => setActivating(undefined)}
                disabled={busy}
              >
                返回
              </button>
              <button
                className="btn btn-primary"
                disabled={busy || !reviewed}
                onClick={() => changeStatus(activating, "active")}
              >
                {busy ? "正在启用…" : "确认启用"}
              </button>
            </div>
          </div>
        </Modal>
      )}
      <ConfirmModal
        open={!!deleting}
        onOpenChange={(open) => !open && !busy && setDeleting(undefined)}
        title="删除这道题目？"
        description="题目将从题库移除，已有面试保留创建时的题目快照。"
        confirmText="删除题目"
        onConfirm={remove}
        busy={busy}
        error={actionError}
      />
    </>
  );
}
