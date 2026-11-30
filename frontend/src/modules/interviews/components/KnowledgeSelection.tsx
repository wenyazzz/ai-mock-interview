"use client";
import { listKnowledgeBases } from "@/modules/knowledge/api";

import { ErrorMessage, Loading } from "@/shared/components/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

export function KnowledgeSelection({
  selected,
  useBank,
  allowBank,
  onChange,
}: {
  selected: string[];
  useBank: boolean;
  allowBank: boolean;
  onChange: (ids: string[], useBank: boolean) => void;
}) {
  const bases = useQuery({
    queryKey: ["knowledge-bases", "interview"],
    queryFn: () => listKnowledgeBases({ limit: 100 }),
  });
  const missing = selected.some(
    (id) => bases.data && !bases.data.items.some((kb) => kb.id === id),
  );
  return (
    <section className="card card-pad mt16 mb16">
      <div className="row between g12">
        <h3>知识资料与题库</h3>
        <Link className="link-btn" href="/knowledge">
          管理知识库
        </Link>
      </div>
      <p className="hint mt8">
        可选最多 5 个知识库。所选资料将作为本场出题与评价的参考。
      </p>
      {bases.isPending && <Loading />}
      {bases.error && (
        <ErrorMessage error={bases.error} retry={() => bases.refetch()} />
      )}
      {bases.data?.items.length === 0 && (
        <p className="small muted mt12">
          还没有知识库，可以先导入内置资料或上传自己的学习材料。
        </p>
      )}
      <div className="mt12">
        {bases.data?.items.map((kb) => (
          <label
            key={kb.id}
            className="row g12 mb12"
            style={{ alignItems: "flex-start" }}
          >
            <input
              type="checkbox"
              checked={selected.includes(kb.id)}
              disabled={!selected.includes(kb.id) && selected.length >= 5}
              onChange={(event) => {
                const ids = event.target.checked
                  ? [...selected, kb.id]
                  : selected.filter((id) => id !== kb.id);
                onChange(ids, ids.length > 0 && useBank);
              }}
            />
            <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
              {kb.name}
              <span className="small muted">
                {" "}
                · {kb.document_count} 份资料 · {kb.active_question_count}{" "}
                道已启用题目
              </span>
            </span>
          </label>
        ))}
      </div>
      {missing && (
        <div className="alert alert-warning">
          原先选择的知识库已不存在，请重新选择。
          <button
            type="button"
            className="link-btn"
            onClick={() =>
              onChange(
                selected.filter((id) =>
                  bases.data?.items.some((kb) => kb.id === id),
                ),
                false,
              )
            }
          >
            清除失效选择
          </button>
        </div>
      )}
      <label className="row g12 mt12" style={{ alignItems: "flex-start" }}>
        <input
          type="checkbox"
          checked={useBank}
          disabled={!selected.length || !allowBank}
          onChange={(event) => onChange(selected, event.target.checked)}
        />
        <span>优先使用题库中已启用的题目</span>
      </label>
      <p className="hint mt8">
        题库按本场难度选择主问题，其余问题结合岗位生成，追问根据你的回答调整。
        {!allowBank && "技术题库适用于专业面和综合面。"}
      </p>
    </section>
  );
}
