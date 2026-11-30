"use client";
import { addDocumentText, uploadDocument } from "@/modules/knowledge/api";

import { ErrorMessage, Modal, Segments } from "@/shared/components/ui";
import { useState } from "react";

export function DocumentUpload({
  baseId,
  onClose,
  onSaved,
}: {
  baseId: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [mode, setMode] = useState<"file" | "text">("file");
  const [file, setFile] = useState<File>();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [sourceVersion, setSourceVersion] = useState("");
  const [license, setLicense] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const fields = {
        title: title.trim() || file?.name || "",
        source_url: sourceUrl.trim(),
        source_version: sourceVersion.trim(),
        license: license.trim(),
      };
      if (mode === "file") {
        if (!file) throw new Error("请选择要上传的文件。");
        if (file.size > 5 * 1024 * 1024)
          throw new Error("单份资料不能超过 5 MB。");
        await uploadDocument(baseId, { file, ...fields });
      } else {
        await addDocumentText(baseId, {
          ...fields,
          content: content.trim(),
        });
      }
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
      title="添加知识资料"
      description="上传可提取文字的文件，或粘贴已整理的内容。记录出处和版本便于后续核对。"
    >
      <form className="knowledge-form" onSubmit={save}>
        <Segments
          label="添加方式"
          value={mode}
          onChange={setMode}
          options={[
            { value: "file", label: "上传文件" },
            { value: "text", label: "粘贴文本" },
          ]}
        />
        {mode === "file" && (
          <label className="knowledge-file">
            资料文件
            <input
              type="file"
              accept=".pdf,.docx,.md,.txt"
              required
              onChange={(event) => {
                const selected = event.target.files?.[0];
                setFile(selected);
                if (!title) setTitle(selected?.name || "");
              }}
            />
            <span className="hint">
              支持 PDF、DOCX、Markdown 和 TXT，最大 5 MB。扫描件需先转换为文字。
            </span>
          </label>
        )}
        <label>
          资料标题
          <input
            className="input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            maxLength={200}
            placeholder="例如：MySQL 事务隔离与锁"
          />
        </label>
        {mode === "text" && (
          <label>
            正文
            <textarea
              className="input"
              rows={9}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              required
              minLength={20}
              maxLength={200000}
              placeholder="粘贴知识讲解、项目说明或已整理的面试资料"
            />
          </label>
        )}
        <label>
          原始出处（可选）
          <input
            className="input"
            type="url"
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
            maxLength={2000}
            placeholder="https://…"
          />
        </label>
        <div className="grid2">
          <label>
            适用版本（可选）
            <input
              className="input"
              value={sourceVersion}
              onChange={(e) => setSourceVersion(e.target.value)}
              maxLength={100}
              placeholder="例如：MySQL 8.4"
            />
          </label>
          <label>
            许可或授权说明（可选）
            <input
              className="input"
              value={license}
              onChange={(e) => setLicense(e.target.value)}
              maxLength={200}
              placeholder="例如：原创、Apache-2.0"
            />
          </label>
        </div>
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
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "正在处理资料…" : "添加资料"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
