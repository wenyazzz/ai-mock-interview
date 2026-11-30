"use client";
import {
  deleteDocument,
  listDocuments,
  searchKnowledge,
} from "@/modules/knowledge/api";

import { DocumentPreview } from "@/modules/knowledge/components/DocumentPreview";
import { DocumentUpload } from "@/modules/knowledge/components/DocumentUpload";
import { Sources } from "@/modules/knowledge/components/Sources";
import type {
  KnowledgeDocument,
  SearchResult,
} from "@/modules/knowledge/types";
import {
  ConfirmModal,
  Empty,
  ErrorMessage,
  Loading,
} from "@/shared/components/ui";
import { displayDate } from "@/shared/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";

export function DocumentsPanel({ baseId }: { baseId: string }) {
  const client = useQueryClient();
  const [page, setPage] = useState(0);
  const documents = useQuery({
    queryKey: ["knowledge-documents", baseId, page],
    queryFn: () => listDocuments(baseId, { limit: 20, offset: page * 20 }),
  });
  const [adding, setAdding] = useState(false);
  const [viewing, setViewing] = useState<string>();
  const [deleting, setDeleting] = useState<KnowledgeDocument>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [deleteError, setDeleteError] = useState<unknown>();
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<SearchResult>();
  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["knowledge-documents", baseId] }),
      client.invalidateQueries({ queryKey: ["knowledge-bases"] }),
      client.invalidateQueries({ queryKey: ["knowledge-questions", baseId] }),
    ]);
  }
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await deleteDocument(deleting.id);
      setDeleting(undefined);
      setResults(undefined);
      if (documents.data?.items.length === 1 && page > 0) setPage(page - 1);
      await refresh();
    } catch (failure) {
      setDeleteError(failure);
    } finally {
      setBusy(false);
    }
  }
  async function search(event: React.FormEvent) {
    event.preventDefault();
    setSearching(true);
    setError(null);
    setResults(undefined);
    try {
      setResults(
        await searchKnowledge(baseId, {
          query: query.trim(),
          limit: 6,
        }),
      );
    } catch (failure) {
      setError(failure);
    } finally {
      setSearching(false);
    }
  }
  return (
    <>
      <div className="row between wrap mb16">
        <div>
          <h2>知识资料</h2>
          <p className="small muted mt4">
            保留原文、出处和版本，供问答与出题时引用。
          </p>
        </div>
        <button
          className="btn btn-primary btn-sm"
          onClick={() => setAdding(true)}
        >
          <Plus size={15} />
          添加资料
        </button>
      </div>
      <form className="knowledge-filter" onSubmit={search}>
        <input
          aria-label="检索资料内容"
          className="input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          maxLength={500}
          placeholder="输入关键词，查找相关原文片段"
        />
        <button
          className="btn btn-outline"
          disabled={searching || !query.trim()}
        >
          <Search size={16} />
          {searching ? "检索中…" : "检索"}
        </button>
        {results && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => {
              setResults(undefined);
              setQuery("");
            }}
          >
            查看全部资料
          </button>
        )}
      </form>
      <ErrorMessage
        error={error || documents.error}
        retry={documents.error ? () => documents.refetch() : undefined}
      />
      {results ? (
        <section aria-label="检索结果">
          <p className="small muted">
            {results.total
              ? `找到 ${results.items.length} 个相关片段`
              : "没有找到相关内容，可以调整关键词或补充资料。"}
          </p>
          <Sources items={results.items} />
        </section>
      ) : documents.isPending ? (
        <Loading />
      ) : documents.data?.items.length ? (
        <section className="card" aria-label="资料列表">
          {documents.data.items.map((document) => (
            <article className="knowledge-row" key={document.id}>
              <div className="grow">
                <div className="row">
                  <FileText size={18} />
                  <button
                    className="link-btn knowledge-row-title"
                    onClick={() => setViewing(document.id)}
                  >
                    {document.title}
                  </button>
                </div>
                <p className="small muted mt8">
                  {document.source_version || "未注明版本"} ·{" "}
                  {document.chunk_count} 个片段 ·{" "}
                  {displayDate(document.created_at)}
                </p>
                {document.license && (
                  <p className="small muted mt4">许可：{document.license}</p>
                )}
              </div>
              <div className="knowledge-actions">
                <button
                  className="btn btn-outline btn-sm"
                  onClick={() => setViewing(document.id)}
                >
                  查看原文
                </button>
                <button
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label={`删除资料 ${document.title}`}
                  onClick={() => {
                    setDeleteError(null);
                    setDeleting(document);
                  }}
                >
                  <Trash2 size={16} />
                </button>
              </div>
            </article>
          ))}
        </section>
      ) : (
        !documents.error && (
          <section className="card">
            <Empty
              title="先添加一份资料"
              description="上传技术文档或粘贴学习笔记，之后可以基于资料提问和生成草稿题。"
            />
          </section>
        )
      )}
      {adding && (
        <DocumentUpload
          baseId={baseId}
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false);
            setResults(undefined);
            setPage(0);
            void refresh();
          }}
        />
      )}
      {viewing && (
        <DocumentPreview id={viewing} onClose={() => setViewing(undefined)} />
      )}
      {!results && documents.data && documents.data.total > 20 && (
        <div className="knowledge-pagination">
          <span className="small muted">
            共 {documents.data.total} 份 · 第 {page + 1} 页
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
            disabled={(page + 1) * 20 >= documents.data.total}
            onClick={() => setPage(page + 1)}
          >
            下一页
          </button>
        </div>
      )}
      <ConfirmModal
        open={!!deleting}
        onOpenChange={(open) => !open && !busy && setDeleting(undefined)}
        title="删除这份资料？"
        description={`删除“${deleting?.title || ""}”及其检索片段。引用它的题目将不能继续启用，已有面试保留当时的资料快照。`}
        confirmText="删除资料"
        onConfirm={remove}
        busy={busy}
        error={deleteError}
      />
    </>
  );
}
