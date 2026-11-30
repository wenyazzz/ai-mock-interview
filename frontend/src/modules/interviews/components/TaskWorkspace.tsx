"use client";
import { submitTask } from "@/modules/interviews/api";
import type { CurrentTask } from "@/modules/interviews/types";
import { ErrorMessage } from "@/shared/components/ui";
import { Check, LoaderCircle, Send } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function TaskWorkspace({
  interviewId,
  task,
  disabled,
  onSubmitted,
  onWorking,
  elapsedMs,
}: {
  interviewId: string;
  task: CurrentTask;
  disabled: boolean;
  onSubmitted: () => void;
  onWorking: () => void;
  elapsedMs: number;
}) {
  const key = `task-draft:${interviewId}:${task.topic_id}:${task.revision}`;
  const [draft, setDraft] = useState(() => {
    const initial = {
      code: task.submission?.code || task.material.code,
      explanation: task.submission?.explanation || "",
      verification_plan: task.submission?.verification_plan || "",
    };
    try {
      return {
        ...initial,
        ...JSON.parse(sessionStorage.getItem(key) || "{}"),
      } as typeof initial;
    } catch {
      return initial;
    }
  });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const requestId = useRef(crypto.randomUUID());
  const workingSent = useRef(false);
  const [initialElapsed] = useState(elapsedMs);
  const [initialRemaining] = useState(
    task.remaining_sec ?? task.material.budget_sec ?? 300,
  );
  const remaining = Math.max(
    0,
    initialRemaining - Math.floor((elapsedMs - initialElapsed) / 1000),
  );
  const submitted =
    saved || ["submitted", "discussion", "completed"].includes(task.state);
  useEffect(() => {
    if (submitted) return;
    try {
      sessionStorage.setItem(key, JSON.stringify(draft));
    } catch {
      /* Memory remains available. */
    }
  }, [key, draft, submitted]);
  const update = (values: Partial<typeof draft>) => {
    if (!workingSent.current) {
      workingSent.current = true;
      onWorking();
    }
    requestId.current = crypto.randomUUID();
    setDraft((previous) => ({ ...previous, ...values }));
  };
  const submit = async () => {
    if (!draft.explanation.trim()) {
      setError(new Error("请先说明你的分析与判断"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await submitTask(interviewId, task.topic_id, {
        client_submission_id: requestId.current,
        material_revision: task.revision,
        ...draft,
      });
      setSaved(true);
      try {
        sessionStorage.removeItem(key);
      } catch {
        /* Optional persistence. */
      }
      onSubmitted();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="task-workspace" aria-labelledby="task-title">
      <div className="row between wrap">
        <h2 id="task-title">{task.material.title}</h2>
        <span className="badge badge-outline">
          {submitted ? "已提交，等待讨论" : "阅读与分析"}
        </span>
      </div>
      <p
        className={`small mt8 ${remaining <= 30 ? "warn" : "muted"}`}
        role="status"
      >
        {remaining > 0
          ? `本任务剩余约 ${Math.floor(remaining / 60)} 分 ${remaining % 60} 秒`
          : "本题时间已到，草稿已保留。请提交已有分析；若连接中断，恢复后可以继续确认提交。"}
      </p>
      <p className="muted mt8">{task.material.context}</p>
      {(task.material.input_conditions || []).length > 0 && (
        <ul>
          {task.material.input_conditions!.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
      {(task.material.constraints || []).length > 0 && (
        <p className="small muted">
          约束：{task.material.constraints!.join("；")}
        </p>
      )}
      <p className="mt8">{task.material.question || task.material.prompt}</p>
      <details className="mt12">
        <summary>查看原始材料</summary>
        <pre className="task-code">{task.material.code}</pre>
      </details>
      <label className="label mt16" htmlFor="task-code">
        代码与修改
      </label>
      <textarea
        id="task-code"
        className="textarea task-code"
        rows={12}
        spellCheck={false}
        value={draft.code}
        disabled={busy || submitted || disabled}
        onChange={(e) => update({ code: e.target.value })}
      />
      <label className="label mt16" htmlFor="task-explanation">
        分析说明
      </label>
      <textarea
        id="task-explanation"
        className="textarea"
        rows={4}
        maxLength={5000}
        value={draft.explanation}
        placeholder="说明问题在哪里、依据是什么，以及你会如何处理。"
        disabled={busy || submitted || disabled}
        onChange={(e) => update({ explanation: e.target.value })}
      />
      <label className="label mt16" htmlFor="task-validation">
        验证计划
      </label>
      <textarea
        id="task-validation"
        className="textarea"
        rows={3}
        maxLength={3000}
        value={draft.verification_plan}
        placeholder="写出测试输入、预期结果和要观察的现象。"
        disabled={busy || submitted || disabled}
        onChange={(e) => update({ verification_plan: e.target.value })}
      />
      <p className="small muted mt8">
        阅读和编辑计入本题时间；不会因停顿自动提交。此工作区不执行代码。
      </p>
      <ErrorMessage error={error} />
      <div className="row end mt16">
        <button
          className="btn btn-primary"
          disabled={busy || submitted || disabled}
          onClick={() => void submit()}
        >
          {busy ? (
            <LoaderCircle className="spin" />
          ) : submitted ? (
            <Check />
          ) : (
            <Send />
          )}
          {submitted ? "提交已保存" : "提交分析，进入讨论"}
        </button>
      </div>
    </section>
  );
}
