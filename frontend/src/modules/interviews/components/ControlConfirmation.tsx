"use client";
import { resolveControl } from "@/modules/interviews/api";
import type { PendingControl } from "@/modules/interviews/state/roomReducer";
import { ErrorMessage } from "@/shared/components/ui";
import { useState } from "react";

export function ControlConfirmation({
  interviewId,
  control,
  onResolved,
  sourceContent,
}: {
  interviewId: string;
  control: PendingControl;
  onResolved: () => void;
  sourceContent?: string;
}) {
  const [target, setTarget] = useState(control.target_turn_id || "");
  const needsTarget = [
    "supplement",
    "self_correction",
    "transcription_correction",
  ].includes(control.action);
  const [content, setContent] = useState(control.proposed_content || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const resolve = async (decision: "confirm" | "as_answer") => {
    setBusy(true);
    setError(null);
    try {
      await resolveControl(interviewId, control.id, {
        decision,
        ...(target ? { target_turn_id: target } : {}),
        content,
      });
      onResolved();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section
      className="card card-pad room-control-confirm"
      aria-labelledby="confirm-control-title"
    >
      <h2 id="confirm-control-title">
        {needsTarget ? "确认这次补充或更正" : "确认操作"}
      </h2>
      <p className="muted mt8">{control.confirmation_message}</p>
      {sourceContent && <p className="small mt8">你刚才说：{sourceContent}</p>}
      {needsTarget && (
        <>
          <label className="label mt16" htmlFor="control-target">
            关联的回答
          </label>
          <select
            id="control-target"
            className="select"
            value={target}
            disabled={busy}
            onChange={(event) => {
              setTarget(event.target.value);
              if (control.action === "transcription_correction")
                setContent(
                  control.candidates.find(
                    (candidate) => candidate.turn_id === event.target.value,
                  )?.content || "",
                );
            }}
          >
            <option value="">选择要关联的回答</option>
            {control.candidates.map((candidate) => (
              <option key={candidate.turn_id} value={candidate.turn_id}>
                {candidate.content.slice(0, 100)}
              </option>
            ))}
          </select>
        </>
      )}
      <label className="label mt16" htmlFor="control-content">
        确认后的内容
      </label>
      <textarea
        id="control-content"
        className="textarea"
        rows={5}
        maxLength={1500}
        value={content}
        disabled={busy}
        onChange={(event) => setContent(event.target.value)}
      />
      <ErrorMessage error={error} />
      <div className="row wrap mt16">
        <button
          className="btn btn-primary"
          disabled={busy || !content.trim() || (needsTarget && !target)}
          onClick={() => void resolve("confirm")}
        >
          {busy ? "正在确认…" : "确认"}
        </button>
        <button
          className="btn btn-outline"
          disabled={busy}
          onClick={() => void resolve("as_answer")}
        >
          作为本题回答
        </button>
      </div>
    </section>
  );
}
