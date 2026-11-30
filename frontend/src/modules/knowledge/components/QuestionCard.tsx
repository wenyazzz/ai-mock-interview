"use client";

import {
  difficultyLabels,
  questionTypeLabels,
  statusLabels,
  type KnowledgeQuestion,
  type QuestionStatus,
} from "@/modules/knowledge/types";
import { useState } from "react";

export function QuestionCard({
  question,
  busy,
  onEdit,
  onStatus,
  onDelete,
}: {
  question: KnowledgeQuestion;
  busy: boolean;
  onEdit: () => void;
  onStatus: (status: QuestionStatus) => void;
  onDelete: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <article className="card card-pad mb16">
      <div className="knowledge-actions mb12">
        <span className="badge badge-outline">
          {questionTypeLabels[question.question_type] || "概念题"}
        </span>
        <span
          className={`badge ${question.status === "active" ? "badge-success" : question.status === "draft" ? "badge-warning" : ""}`}
        >
          {statusLabels[question.status]}
        </span>
        <span className="badge badge-outline">
          {difficultyLabels[question.difficulty]}
        </span>
        <span className="small muted">版本 {question.version}</span>
      </div>
      <h3 className="knowledge-content">{question.question}</h3>
      <div className="knowledge-actions mt16">
        <button
          className="btn btn-outline btn-sm"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? "收起答案与依据" : "查看答案与依据"}
        </button>
        <button
          className="btn btn-ghost btn-sm"
          onClick={onEdit}
          disabled={busy}
        >
          编辑
        </button>
        {question.status !== "active" ? (
          <button
            className="btn btn-soft btn-sm"
            onClick={() => onStatus("active")}
            disabled={busy}
          >
            审核并启用
          </button>
        ) : (
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => onStatus("draft")}
            disabled={busy}
          >
            停用
          </button>
        )}
        {question.status !== "archived" && (
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => onStatus("archived")}
            disabled={busy}
          >
            归档
          </button>
        )}
        <button
          className="btn btn-ghost btn-sm"
          onClick={onDelete}
          disabled={busy}
        >
          删除
        </button>
      </div>
      {expanded && (
        <div className="knowledge-question-body">
          <div className="knowledge-question-full">
            <h3>参考答案</h3>
            <p className="knowledge-content">
              {question.reference_answer || "尚未填写，启用前请补充。"}
            </p>
          </div>
          <div>
            <h3>答案要点</h3>
            {question.key_points.length ? (
              <ul>
                {question.key_points.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            ) : (
              <p className="small muted">尚未填写</p>
            )}
          </div>
          <div>
            <h3>评分标准</h3>
            {question.scoring_rubric.length ? (
              <ul>
                {question.scoring_rubric.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            ) : (
              <p className="small muted">尚未填写</p>
            )}
          </div>
          {question.follow_ups.length > 0 && (
            <div className="knowledge-question-full">
              <h3>可用追问</h3>
              <ol>
                {question.follow_ups.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ol>
            </div>
          )}
          <div className="knowledge-question-full">
            <h3>资料引用</h3>
            {question.source_refs.length ? (
              question.source_refs.map((ref, i) => (
                <blockquote
                  className="knowledge-source knowledge-content small"
                  key={`${ref.chunk_id}-${i}`}
                >
                  {ref.quote}
                </blockquote>
              ))
            ) : (
              <p className="small muted">原创题，未关联资料引用。</p>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
