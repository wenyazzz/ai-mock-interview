"use client";
import {
  createKnowledgeBase,
  updateKnowledgeBase,
} from "@/modules/knowledge/api";

import {
  roleLabels,
  type CreateKnowledgeBaseInput,
  type KnowledgeBase,
} from "@/modules/knowledge/types";
import { ErrorMessage, Modal } from "@/shared/components/ui";
import { useState } from "react";

export function BaseEditor({
  existing,
  onClose,
  onSaved,
}: {
  existing?: KnowledgeBase;
  onClose: () => void;
  onSaved: (base: KnowledgeBase) => void;
}) {
  const [name, setName] = useState(existing?.name || "");
  const [description, setDescription] = useState(existing?.description || "");
  const [role, setRole] = useState<
    NonNullable<CreateKnowledgeBaseInput["role"]>
  >(
    (existing?.role || "backend") as NonNullable<
      CreateKnowledgeBaseInput["role"]
    >,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await (existing
        ? updateKnowledgeBase(existing.id, {
            name: name.trim(),
            description: description.trim(),
            role,
          })
        : createKnowledgeBase({
            name: name.trim(),
            description: description.trim(),
            role,
          }));
      onSaved(result);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      onOpenChange={(open) => !open && !busy && onClose()}
      title={existing ? "编辑知识库" : "创建知识库"}
      description="按岗位或学习主题组织资料与题目。"
    >
      <form className="knowledge-form" onSubmit={save}>
        <label>
          名称
          <input
            autoFocus
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            maxLength={100}
            placeholder="例如：Java 后端面试准备"
          />
        </label>
        <label>
          适用方向
          <select
            className="select"
            value={role}
            onChange={(e) => setRole(e.target.value as typeof role)}
          >
            {Object.entries(roleLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          说明
          <textarea
            className="input"
            rows={3}
            maxLength={1000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="记录资料范围、目标岗位或使用方式"
          />
        </label>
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
          <button className="btn btn-primary" disabled={busy || !name.trim()}>
            {busy ? "正在保存…" : "保存知识库"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
