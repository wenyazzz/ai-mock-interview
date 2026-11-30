"use client";
import { deleteKnowledgeBase, getKnowledgeBase } from "@/modules/knowledge/api";

import { BaseEditor } from "@/modules/knowledge/components/BaseEditor";
import { DocumentsPanel } from "@/modules/knowledge/components/DocumentsPanel";
import "@/modules/knowledge/components/knowledge.css";
import { KnowledgeAsk } from "@/modules/knowledge/components/KnowledgeAsk";
import { QuestionsPanel } from "@/modules/knowledge/components/QuestionsPanel";
import { roleLabels } from "@/modules/knowledge/types";
import { ConfirmModal, ErrorMessage, Loading } from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Edit3, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

const tabs = [
  { id: "documents", label: "资料" },
  { id: "questions", label: "题库" },
  { id: "ask", label: "资料问答" },
];

export function KnowledgeDetailPage({ id }: { id: string }) {
  const client = useQueryClient();
  const router = useRouter();
  const base = useQuery({
    queryKey: ["knowledge-bases", id],
    queryFn: () => getKnowledgeBase(id),
  });
  const [tab, setTab] = useState("documents");
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await deleteKnowledgeBase(id);
      await client.invalidateQueries({ queryKey: ["knowledge-bases"] });
      router.push("/knowledge");
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  const data = base.data;
  return (
    <div className="page knowledge-page">
      <Link className="row small mb16" href="/knowledge">
        <ArrowLeft size={15} />
        全部知识库
      </Link>
      {base.isPending ? (
        <Loading />
      ) : base.error ? (
        <ErrorMessage error={base.error} retry={() => base.refetch()} />
      ) : (
        data && (
          <>
            <div className="page-head">
              <div>
                <h1>{data.name}</h1>
                <p>
                  {data.description || "上传资料、整理题目，并在面试中使用。"}
                </p>
                <div className="knowledge-stats">
                  <span>{roleLabels[data.role] || data.role}</span>
                  <span>{data.document_count} 份资料</span>
                  <span>{data.question_count} 道题目</span>
                  <span>{data.active_question_count} 道已启用</span>
                </div>
              </div>
              <div className="knowledge-actions">
                <button
                  className="btn btn-outline btn-sm"
                  onClick={() => setEditing(true)}
                >
                  <Edit3 size={14} />
                  编辑
                </button>
                <button
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label="删除知识库"
                  onClick={() => {
                    setError(null);
                    setDeleting(true);
                  }}
                >
                  <Trash2 size={16} />
                </button>
                <Link
                  className="btn btn-primary"
                  href={`/interviews/new?knowledge_base_id=${encodeURIComponent(id)}${data.active_question_count ? "&use_question_bank=true" : ""}`}
                >
                  用于面试
                  <ArrowRight size={15} />
                </Link>
              </div>
            </div>
            <div
              className="knowledge-tabs"
              role="tablist"
              aria-label="知识库内容"
            >
              {tabs.map((item, index) => (
                <button
                  key={item.id}
                  id={`knowledge-tab-${item.id}`}
                  role="tab"
                  aria-selected={tab === item.id}
                  aria-controls={`knowledge-panel-${item.id}`}
                  tabIndex={tab === item.id ? 0 : -1}
                  onClick={() => setTab(item.id)}
                  onKeyDown={(event) => {
                    const next =
                      event.key === "ArrowRight"
                        ? (index + 1) % tabs.length
                        : event.key === "ArrowLeft"
                          ? (index + tabs.length - 1) % tabs.length
                          : event.key === "Home"
                            ? 0
                            : event.key === "End"
                              ? tabs.length - 1
                              : -1;
                    if (next < 0) return;
                    event.preventDefault();
                    setTab(tabs[next].id);
                    event.currentTarget.parentElement
                      ?.querySelectorAll<HTMLButtonElement>("[role=tab]")
                      [next]?.focus();
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <div
              role="tabpanel"
              id={`knowledge-panel-${tab}`}
              aria-labelledby={`knowledge-tab-${tab}`}
            >
              {tab === "documents" ? (
                <DocumentsPanel baseId={id} />
              ) : tab === "questions" ? (
                <QuestionsPanel
                  baseId={id}
                  hasDocuments={data.document_count > 0}
                />
              ) : (
                <KnowledgeAsk
                  baseId={id}
                  hasDocuments={data.document_count > 0}
                />
              )}
            </div>
            {editing && (
              <BaseEditor
                existing={data}
                onClose={() => setEditing(false)}
                onSaved={() => {
                  setEditing(false);
                  void client.invalidateQueries({
                    queryKey: ["knowledge-bases"],
                  });
                }}
              />
            )}
            <ConfirmModal
              open={deleting}
              onOpenChange={(open) => !busy && setDeleting(open)}
              title="删除这个知识库？"
              description={`将删除“${data.name}”中的资料、题目和生成记录。已有面试保留当时的内容快照。`}
              confirmText="删除知识库"
              onConfirm={remove}
              busy={busy}
              error={error}
            />
          </>
        )
      )}
    </div>
  );
}
