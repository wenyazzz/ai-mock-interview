"use client";
import {
  listGenerations,
  retryGeneration,
  startGeneration,
} from "@/modules/knowledge/api";

import {
  difficultyLabels,
  questionTypeLabels,
  type Difficulty,
  type Generation,
  type Items,
  type QuestionType,
} from "@/modules/knowledge/types";
import { ErrorMessage, Modal } from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

export function GenerationList({ baseId }: { baseId: string }) {
  const client = useQueryClient();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState<string>();
  const generations = useQuery({
    queryKey: ["knowledge-generations", baseId],
    queryFn: async () => {
      const result = await listGenerations(baseId, {});
      const old = client.getQueryData<Items<Generation>>([
        "knowledge-generations",
        baseId,
      ]);
      if (
        result.items.some(
          (item) =>
            item.status === "succeeded" &&
            !old?.items.some(
              (previous) =>
                previous.id === item.id && previous.status === "succeeded",
            ),
        )
      ) {
        void client.invalidateQueries({
          queryKey: ["knowledge-questions", baseId],
        });
        void client.invalidateQueries({ queryKey: ["knowledge-bases"] });
      }
      return result;
    },
    refetchInterval: (query) =>
      query.state.data?.items.some((item) =>
        ["pending", "running"].includes(item.status),
      )
        ? 2000
        : false,
  });
  async function retry(id: string) {
    setBusy(id);
    setError(null);
    try {
      await retryGeneration(id);
      await client.invalidateQueries({
        queryKey: ["knowledge-generations", baseId],
      });
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(undefined);
    }
  }
  return (
    <>
      <ErrorMessage
        error={error || generations.error}
        retry={generations.error ? () => generations.refetch() : undefined}
      />
      {generations.data?.items.slice(0, 3).map((task) => (
        <div className="knowledge-task" key={task.id} role="status">
          <div className="row between wrap">
            <span>
              {task.status === "pending"
                ? "等待生成"
                : task.status === "running"
                  ? "正在生成题目…"
                  : task.status === "failed"
                    ? "题目生成失败"
                    : `已生成 ${task.generated_count} 道草稿题`}
              <span className="small muted">
                {" "}
                · 目标 {task.requested_count} 道
              </span>
            </span>
            {task.status === "failed" && (
              <button
                className="btn btn-outline btn-sm"
                disabled={!!busy}
                onClick={() => retry(task.id)}
              >
                {busy === task.id ? "正在重试…" : "重试生成"}
              </button>
            )}
          </div>
          {task.error && (
            <p
              className={`small ${task.status === "failed" ? "bad" : "warn"} mt8`}
            >
              {task.error}
            </p>
          )}
          {task.status === "succeeded" && (
            <p className="small muted mt4">
              请核对每道题的答案、评分标准和资料引用，再启用用于面试。
            </p>
          )}
        </div>
      ))}
    </>
  );
}

export function GenerateQuestions({
  baseId,
  onClose,
  onCreated,
}: {
  baseId: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [count, setCount] = useState(5);
  const [difficulty, setDifficulty] = useState<Difficulty>("junior");
  const [questionType, setQuestionType] = useState<QuestionType>("knowledge");
  const [topic, setTopic] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function generate(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await startGeneration(baseId, {
        count,
        difficulty,
        question_type: questionType,
        topic: topic.trim(),
      });
      onCreated();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      onOpenChange={(open) => !open && !busy && onClose()}
      title="根据资料生成题目"
      description="使用已配置的模型，从本知识库资料中整理题目、答案要点和追问，结果先保存为草稿。"
    >
      <form className="knowledge-form" onSubmit={generate}>
        <label>
          题型
          <select
            className="select"
            value={questionType}
            onChange={(e) => setQuestionType(e.target.value as QuestionType)}
          >
            {Object.entries(questionTypeLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="grid2">
          <label>
            生成数量
            <input
              className="input"
              type="number"
              min={1}
              max={10}
              required
              value={count}
              onChange={(e) => setCount(Number(e.target.value))}
            />
          </label>
          <label>
            难度
            <select
              className="select"
              value={difficulty}
              onChange={(e) => setDifficulty(e.target.value as Difficulty)}
            >
              {Object.entries(difficultyLabels).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label>
          考察主题（可选）
          <input
            className="input"
            maxLength={200}
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="例如：事务隔离、工具调用失败恢复"
          />
        </label>
        <ErrorMessage error={error} />
        <div className="row end">
          <button
            type="button"
            className="btn btn-outline"
            onClick={onClose}
            disabled={busy}
          >
            取消
          </button>
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "正在提交…" : "生成草稿题"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
