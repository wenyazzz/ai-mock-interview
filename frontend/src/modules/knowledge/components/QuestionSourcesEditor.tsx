"use client";
import { getDocument, listDocuments } from "@/modules/knowledge/api";

import type { QuestionFields } from "@/modules/knowledge/types";
import { ErrorMessage, Loading } from "@/shared/components/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";

export function QuestionSourcesEditor({
  baseId,
  value,
  onChange,
}: {
  baseId: string;
  value: QuestionFields["source_refs"];
  onChange: (refs: QuestionFields["source_refs"]) => void;
}) {
  const documents = useInfiniteQuery({
    queryKey: ["knowledge-documents", baseId, "selection"],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      listDocuments(baseId, { limit: 100, offset: pageParam }),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
  });
  const [documentId, setDocumentId] = useState("");
  const [chunkId, setChunkId] = useState("");
  const [quote, setQuote] = useState("");
  const document = useQuery({
    queryKey: ["knowledge-document", documentId],
    queryFn: () => getDocument(documentId),
    enabled: !!documentId,
  });
  const chunk = document.data?.chunks.find((item) => item.id === chunkId);
  const validQuote =
    !!chunk && !!quote.trim() && chunk.content.includes(quote.trim());
  return (
    <section className="knowledge-source-editor">
      <h3>资料依据</h3>
      <p className="hint">
        从资料中选择原文引用，便于审核答案。原创题可以不添加引用。
      </p>
      {value.map((reference, index) => (
        <div
          className="knowledge-source"
          key={`${reference.chunk_id}-${index}`}
        >
          <p className="knowledge-content small">{reference.quote}</p>
          <button
            type="button"
            className="link-btn mt8"
            onClick={() => onChange(value.filter((_, i) => i !== index))}
          >
            移除这条引用
          </button>
        </div>
      ))}
      <ErrorMessage error={documents.error || document.error} />
      <label>
        选择资料
        <select
          className="select"
          value={documentId}
          onChange={(e) => {
            setDocumentId(e.target.value);
            setChunkId("");
            setQuote("");
          }}
        >
          <option value="">选择一份已上传资料</option>
          {documents.data?.pages
            .flatMap((page) => page.items)
            .map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
        </select>
      </label>
      {documents.hasNextPage && (
        <button
          type="button"
          className="link-btn"
          disabled={documents.isFetchingNextPage}
          onClick={() => documents.fetchNextPage()}
        >
          {documents.isFetchingNextPage ? "正在加载…" : "加载更多资料"}
        </button>
      )}
      {documentId && document.isPending && <Loading text="正在读取资料片段…" />}
      {document.data && (
        <label>
          选择片段
          <select
            className="select"
            value={chunkId}
            onChange={(e) => {
              const selected = document.data.chunks.find(
                (item) => item.id === e.target.value,
              );
              setChunkId(e.target.value);
              setQuote(selected?.content.slice(0, 1000) || "");
            }}
          >
            <option value="">选择引用片段</option>
            {document.data.chunks.map((item, index) => (
              <option key={item.id} value={item.id}>
                片段 {index + 1} · {item.content.slice(0, 65)}
              </option>
            ))}
          </select>
        </label>
      )}
      {chunk && (
        <>
          <details>
            <summary>查看该片段原文</summary>
            <p className="knowledge-content small mt8">{chunk.content}</p>
          </details>
          <label>
            引用原文
            <textarea
              className="input"
              rows={4}
              value={quote}
              maxLength={2000}
              onChange={(e) => setQuote(e.target.value)}
            />
            <span className="hint">可以缩短引用，但须保留原文措辞。</span>
          </label>
          {quote.trim() && !validQuote && (
            <p className="small bad" role="status">
              引用须逐字出现在所选片段中。
            </p>
          )}
          <button
            type="button"
            className="btn btn-outline"
            disabled={
              !validQuote ||
              value.some(
                (item) =>
                  item.chunk_id === chunkId && item.quote === quote.trim(),
              )
            }
            onClick={() => {
              onChange([...value, { chunk_id: chunkId, quote: quote.trim() }]);
              setChunkId("");
              setQuote("");
            }}
          >
            添加这条引用
          </button>
        </>
      )}
    </section>
  );
}
