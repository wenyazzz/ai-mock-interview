"use client";
import { appendAnswer, reviseAnswer } from "@/modules/interviews/api";
import type { Turn } from "@/modules/interviews/types";
import { ErrorMessage, Modal } from "@/shared/components/ui";
import { useState } from "react";

export function AnswerEdit({
  interviewId,
  turns,
  onClose,
  onSaved,
}: {
  interviewId: string;
  turns: Turn[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const answers = turns.filter(
    (turn) =>
      turn.role === "candidate" &&
      !["no_input", "control", "meta"].includes(turn.kind),
  );
  const [targetId, setTargetId] = useState(answers.at(-1)?.id || "");
  const [kind, setKind] = useState<
    "supplement" | "self_correction" | "transcription"
  >("supplement");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [messageId] = useState(() => crypto.randomUUID());
  const target = answers.find((turn) => turn.id === targetId);
  const submit = async () => {
    if (!target || !content.trim()) return;
    setBusy(true);
    setError(null);
    try {
      if (kind === "transcription")
        await reviseAnswer(interviewId, target.id, {
          base_revision: target.revision || 1,
          content: content.trim(),
          reason: "用户核对转写",
          source: "user_correction",
        });
      else {
        if (!target.question_turn_id)
          throw new Error("原回答缺少问题记录，无法追加内容");
        await appendAnswer(interviewId, {
          kind,
          target_question_turn_id: target.question_turn_id,
          content: content.trim(),
          client_msg_id: messageId,
        });
      }
      onSaved();
      onClose();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      title="补充与更正回答"
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <p className="small muted mb16">
        选择要关联的原回答。转写更正保留原始记录，技术纠正会保留你的自我修正过程。
      </p>
      <label className="label" htmlFor="edit-target">
        目标回答
      </label>
      <select
        id="edit-target"
        className="select"
        value={targetId}
        onChange={(e) => {
          setTargetId(e.target.value);
          setContent("");
        }}
      >
        {answers.map((turn) => (
          <option key={turn.id} value={turn.id}>
            {turn.content.slice(0, 80)}
          </option>
        ))}
      </select>
      <label className="label mt16" htmlFor="edit-kind">
        这次修改
      </label>
      <select
        id="edit-kind"
        className="select"
        value={kind}
        onChange={(e) => {
          setKind(e.target.value as typeof kind);
          setContent(
            e.target.value === "transcription" ? target?.content || "" : "",
          );
        }}
      >
        <option value="supplement">补充一个内容</option>
        <option value="self_correction">纠正技术观点</option>
        <option value="transcription">修正语音转写</option>
      </select>
      {target?.audio_url && kind === "transcription" && (
        <audio
          className="mt12"
          controls
          preload="none"
          src={target.audio_url}
          aria-label="核对原始录音"
        />
      )}
      <label className="label mt16" htmlFor="edit-content">
        {kind === "transcription" ? "核对后的完整回答" : "补充或纠正的内容"}
      </label>
      <textarea
        id="edit-content"
        className="textarea"
        rows={6}
        value={content}
        maxLength={1500}
        onChange={(e) => setContent(e.target.value)}
        disabled={busy}
      />
      <ErrorMessage error={error} />
      <div className="row end mt16">
        <button className="btn btn-outline" disabled={busy} onClick={onClose}>
          取消
        </button>
        <button
          className="btn btn-primary"
          disabled={busy || !target || !content.trim()}
          onClick={() => void submit()}
        >
          {busy ? "正在保存…" : "保存更正"}
        </button>
      </div>
    </Modal>
  );
}
