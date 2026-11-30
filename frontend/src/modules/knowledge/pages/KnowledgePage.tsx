"use client";
import {
  importBuiltinKnowledge,
  listKnowledgeBases,
} from "@/modules/knowledge/api";

import { BaseEditor } from "@/modules/knowledge/components/BaseEditor";
import "@/modules/knowledge/components/knowledge.css";
import { roleLabels } from "@/modules/knowledge/types";
import { Empty, ErrorMessage, Loading } from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Download, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

export function KnowledgePage() {
  const router = useRouter();
  const client = useQueryClient();
  const [page, setPage] = useState(0);
  const bases = useQuery({
    queryKey: ["knowledge-bases", "list", page],
    queryFn: () => listKnowledgeBases({ limit: 20, offset: page * 20 }),
  });
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [notice, setNotice] = useState("");
  async function importBuiltin() {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await importBuiltinKnowledge();
      await client.invalidateQueries({ queryKey: ["knowledge-bases"] });
      setPage(0);
      setNotice(
        "已准备好后端与 Agent 内置资料。重复导入不会覆盖已有内容，可进入知识库查看并生成题目。",
      );
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page knowledge-page">
      <div className="page-head">
        <div>
          <h1>知识库与题库</h1>
          <p>整理备考资料，审核参考题目，让面试围绕你准备的内容展开。</p>
        </div>
        <div className="knowledge-actions">
          <button
            className="btn btn-outline"
            onClick={importBuiltin}
            disabled={busy}
          >
            <Download size={16} />
            {busy ? "正在导入…" : "导入内置资料"}
          </button>
          <button className="btn btn-primary" onClick={() => setCreating(true)}>
            <Plus size={16} />
            创建知识库
          </button>
        </div>
      </div>
      <ErrorMessage
        error={error || bases.error}
        retry={bases.error ? () => bases.refetch() : undefined}
      />
      {notice && (
        <p className="alert alert-success mb16" role="status">
          {notice}
        </p>
      )}
      {bases.isPending ? (
        <Loading />
      ) : bases.data?.items.length ? (
        <section className="card" aria-label="我的知识库">
          {bases.data.items.map((base) => (
            <article className="knowledge-row" key={base.id}>
              <div className="grow">
                <div className="row">
                  <BookOpen size={19} />
                  <Link
                    className="knowledge-row-title"
                    href={`/knowledge/${base.id}`}
                  >
                    {base.name}
                  </Link>
                  <span className="badge">
                    {roleLabels[base.role] || base.role}
                  </span>
                </div>
                {base.description && (
                  <p className="muted mt8">{base.description}</p>
                )}
                <div className="knowledge-stats">
                  <span>
                    <b>{base.document_count}</b> 份资料
                  </span>
                  <span>
                    <b>{base.question_count}</b> 道题目
                  </span>
                  <span>
                    <b>{base.active_question_count}</b> 道已启用
                  </span>
                </div>
              </div>
              <Link className="btn btn-outline" href={`/knowledge/${base.id}`}>
                管理资料与题目
              </Link>
            </article>
          ))}
        </section>
      ) : (
        !bases.error && (
          <section className="card">
            <Empty
              title="建立第一份备考资料库"
              description="上传 PDF、DOCX、Markdown 或文本，也可以先导入已有的后端与 Agent 资料。"
            >
              <button
                className="btn btn-primary"
                onClick={() => setCreating(true)}
              >
                创建知识库
              </button>
            </Empty>
          </section>
        )
      )}
      {bases.data && bases.data.total > 20 && (
        <div className="knowledge-pagination">
          <span className="small muted">
            共 {bases.data.total} 个 · 第 {page + 1} 页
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
            disabled={(page + 1) * 20 >= bases.data.total}
            onClick={() => setPage(page + 1)}
          >
            下一页
          </button>
        </div>
      )}
      {creating && (
        <BaseEditor
          onClose={() => setCreating(false)}
          onSaved={(base) => {
            void client.invalidateQueries({ queryKey: ["knowledge-bases"] });
            router.push(`/knowledge/${base.id}`);
          }}
        />
      )}
    </div>
  );
}
