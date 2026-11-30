"use client";
import { askKnowledge } from "@/modules/knowledge/api";

import { Sources } from "@/modules/knowledge/components/Sources";
import type { KnowledgeAnswer } from "@/modules/knowledge/types";
import { ErrorMessage, Loading } from "@/shared/components/ui";
import { useState } from "react";

export function KnowledgeAsk({
  baseId,
  hasDocuments,
}: {
  baseId: string;
  hasDocuments: boolean;
}) {
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState("");
  const [result, setResult] = useState<KnowledgeAnswer>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function ask(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setResult(undefined);
    setAsked(question.trim());
    try {
      setResult(
        await askKnowledge(baseId, {
          question: question.trim(),
        }),
      );
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <h2>基于资料问答</h2>
      <p className="muted small mt8 mb16">
        回答使用本知识库中检索到的片段。展开来源可以核对原文；资料不足时会说明缺少依据。
      </p>
      {!hasDocuments && (
        <p className="alert mb16">请先在“资料”中添加内容，再开始提问。</p>
      )}
      <form className="knowledge-form" onSubmit={ask}>
        <label>
          你的问题
          <textarea
            className="input"
            rows={3}
            maxLength={2000}
            required
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="例如：事务隔离级别如何影响并发读取？"
          />
        </label>
        <div className="row end">
          <button
            className="btn btn-primary"
            disabled={busy || !hasDocuments || !question.trim()}
          >
            {busy ? "正在查阅资料…" : "查阅资料并回答"}
          </button>
        </div>
      </form>
      <ErrorMessage error={error} />
      {busy && <Loading text="正在检索相关资料并整理回答…" />}
      {result && (
        <article className="knowledge-answer" aria-live="polite">
          <h3>{asked}</h3>
          <p className="knowledge-content mt16">{result.answer}</p>
          {result.has_evidence && result.citations.length > 0 ? (
            <div className="mt24">
              <h3>本次引用的资料</h3>
              <Sources items={result.citations} />
            </div>
          ) : (
            <p className="small muted mt16">
              本次未找到足以回答的资料。可以补充相关文档后再次提问。
            </p>
          )}
        </article>
      )}
    </section>
  );
}
