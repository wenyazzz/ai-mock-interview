"use client";
import { getDocument } from "@/modules/knowledge/api";

import { safeSourceUrl } from "@/shared/utils/urls";
import { ErrorMessage, Loading, Modal } from "@/shared/components/ui";
import { useQuery } from "@tanstack/react-query";

export function DocumentPreview({
  id,
  onClose,
}: {
  id: string;
  onClose: () => void;
}) {
  const document = useQuery({
    queryKey: ["knowledge-document", id],
    queryFn: () => getDocument(id),
  });
  const data = document.data;
  const sourceUrl = data && safeSourceUrl(data.source_url);
  return (
    <Modal
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title={data?.title || "资料原文"}
      description="查看上传资料及其出处，核对题目和回答所用的依据。"
    >
      <ErrorMessage error={document.error} retry={() => document.refetch()} />
      {document.isPending ? (
        <Loading />
      ) : (
        data && (
          <>
            <div className="knowledge-stats mb16">
              <span>版本：{data.source_version || "未注明"}</span>
              <span>许可：{data.license || "未注明"}</span>
              <span>{data.chunk_count} 个片段</span>
            </div>
            {sourceUrl && (
              <p className="mb16">
                <a href={sourceUrl} target="_blank" rel="noreferrer">
                  打开原始出处
                </a>
              </p>
            )}
            <div className="knowledge-preview knowledge-content">
              {data.content}
            </div>
          </>
        )
      )}
    </Modal>
  );
}
