"use client";

import { DocumentPreview } from "@/modules/knowledge/components/DocumentPreview";
import { safeSourceUrl } from "@/shared/utils/urls";
import type { SearchHit } from "@/modules/knowledge/types";
import { useState } from "react";

export function Sources({ items }: { items: SearchHit[] }) {
  const [viewing, setViewing] = useState<string>();
  return (
    <>
      {items.map((source, index) => (
        <details className="knowledge-source" key={source.chunk_id}>
          <summary>
            [{index + 1}] {source.title}
            {source.source_version ? ` · ${source.source_version}` : ""}
          </summary>
          <blockquote>{source.text}</blockquote>
          <div className="knowledge-actions">
            <button
              type="button"
              className="link-btn"
              onClick={() => setViewing(source.document_id)}
            >
              查看完整资料
            </button>
            {safeSourceUrl(source.source_url) && (
              <a
                href={safeSourceUrl(source.source_url)}
                target="_blank"
                rel="noreferrer"
              >
                原始出处
              </a>
            )}
            {source.license && (
              <span className="small muted">{source.license}</span>
            )}
          </div>
        </details>
      ))}
      {viewing && (
        <DocumentPreview id={viewing} onClose={() => setViewing(undefined)} />
      )}
    </>
  );
}
