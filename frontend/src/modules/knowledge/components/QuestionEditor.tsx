"use client";
import { createQuestion, updateQuestion } from "@/modules/knowledge/api";

import { QuestionSourcesEditor } from "@/modules/knowledge/components/QuestionSourcesEditor";
import {
  difficultyLabels,
  questionTypeLabels,
  type Difficulty,
  type KnowledgeQuestion,
  type QuestionFields,
  type QuestionType,
} from "@/modules/knowledge/types";
import { ErrorMessage, Modal } from "@/shared/components/ui";
import { useState } from "react";

const lines = (value: string) =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

export function QuestionEditor({
  baseId,
  existing,
  onClose,
  onSaved,
}: {
  baseId: string;
  existing?: KnowledgeQuestion;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [question, setQuestion] = useState(existing?.question || "");
  const [questionType, setQuestionType] = useState<QuestionType>(
    existing?.question_type || "knowledge",
  );
  const [answer, setAnswer] = useState(existing?.reference_answer || "");
  const [keyPoints, setKeyPoints] = useState(
    existing?.key_points.join("\n") || "",
  );
  const [rubric, setRubric] = useState(
    existing?.scoring_rubric.join("\n") || "",
  );
  const [followUps, setFollowUps] = useState(
    existing?.follow_ups.join("\n") || "",
  );
  const [difficulty, setDifficulty] = useState<Difficulty>(
    existing?.difficulty || "junior",
  );
  const [refs, setRefs] = useState<QuestionFields["source_refs"]>(
    existing?.source_refs || [],
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: QuestionFields = {
        question: question.trim(),
        question_type: questionType,
        reference_answer: answer.trim(),
        key_points: lines(keyPoints),
        scoring_rubric: lines(rubric),
        follow_ups: lines(followUps),
        difficulty,
        status: "draft",
        source_refs: refs,
      };
      if (body.key_points.length > 12 || body.scoring_rubric.length > 12)
        throw new Error("答案要点和评分标准分别最多填写 12 项。");
      if (body.follow_ups.length > 5)
        throw new Error("每道题最多填写 5 个追问。");
      if (body.follow_ups.some((item) => item.length > 60))
        throw new Error("每个追问不能超过 60 字，请只追问一个明确问题。");
      if (questionType === "scenario" && !/假设|如果|假如/.test(body.question))
        throw new Error("场景题请用“假设”“如果”或“假如”明确给出条件。");
      if (
        [...body.key_points, ...body.scoring_rubric, ...body.follow_ups].some(
          (item) => item.length > 1000,
        )
      )
        throw new Error("每条要点、评分标准或追问不能超过 1000 字。");
      if (body.source_refs.length > 12)
        throw new Error("每道题最多添加 12 条资料引用。");
      await (existing
        ? updateQuestion(existing.id, { ...body, version: existing.version })
        : createQuestion(baseId, body));
      onSaved();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      wide
      onOpenChange={(open) => !open && !busy && onClose()}
      title={existing ? "编辑题目" : "新增题目"}
      description="保存为草稿，核对答案、评分标准和来源后再启用。已启用题目修改后需要重新审核。"
    >
      <form className="knowledge-form" onSubmit={save}>
        <label>
          题目
          <textarea
            className="input"
            rows={3}
            required
            minLength={10}
            maxLength={120}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="围绕一个明确考察目标提问，10～120 字"
          />
        </label>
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
          {questionType === "scenario" && (
            <span className="hint">用“假设”“如果”或“假如”说明场景条件。</span>
          )}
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
        <label>
          参考答案
          <textarea
            className="input"
            rows={5}
            maxLength={12000}
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            placeholder="说明原理、适用条件与合理的替代解法"
          />
        </label>
        <label>
          答案要点（每行一项）
          <textarea
            className="input"
            rows={3}
            value={keyPoints}
            onChange={(e) => setKeyPoints(e.target.value)}
            placeholder="例如：明确事务边界\n解释并发冲突如何处理"
          />
        </label>
        <label>
          评分标准（每行一项）
          <textarea
            className="input"
            rows={3}
            value={rubric}
            onChange={(e) => setRubric(e.target.value)}
            placeholder="描述能够观察到的回答表现与判断依据"
          />
        </label>
        <label>
          追问（每行一题）
          <textarea
            className="input"
            rows={3}
            value={followUps}
            onChange={(e) => setFollowUps(e.target.value)}
            placeholder="根据回答进一步核实实现、取舍或边界"
          />
        </label>
        <QuestionSourcesEditor
          baseId={baseId}
          value={refs}
          onChange={setRefs}
        />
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
          <button
            className="btn btn-primary"
            disabled={busy || !question.trim()}
          >
            {busy ? "正在保存…" : "保存草稿"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
