"use client";
import {
  deleteModelConfig,
  getModelAssignments,
  listModelConfigs,
  setModelAssignments,
  testModelConfig,
} from "@/modules/model_config/api";

import { ModelForm } from "@/modules/model_config/components/ModelForm";
import type { AssignmentTask, Provider } from "@/modules/model_config/types";
import {
  ConfirmModal,
  Empty,
  ErrorMessage,
  Loading,
  Modal,
} from "@/shared/components/ui";
import { displayDate } from "@/shared/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Edit3, Plus, Trash2, Zap } from "lucide-react";
import { useState } from "react";

export function ModelsPanel() {
  const client = useQueryClient();
  const providers = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
  });
  const assignments = useQuery({
    queryKey: ["model-assignments"],
    queryFn: () => getModelAssignments(),
  });
  const [editing, setEditing] = useState<Provider | null | undefined>();
  const [deleting, setDeleting] = useState<Provider | null>(null);
  const [assignmentDraft, setAssignmentDraft] = useState<Record<
    AssignmentTask,
    string | null
  > | null>(null);
  const values = assignmentDraft ??
    assignments.data?.assignments ?? {
      default: null,
      interviewer: null,
      judge: null,
      reporter: null,
      parser: null,
    };
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState("");
  const [error, setError] = useState<unknown>();
  function setValues(
    updater: (
      value: Record<AssignmentTask, string | null>,
    ) => Record<AssignmentTask, string | null>,
  ) {
    setAssignmentDraft(updater(values));
  }
  async function refresh() {
    await client.invalidateQueries({ queryKey: ["model-configs"] });
    await client.invalidateQueries({ queryKey: ["model-assignments"] });
  }
  async function saveAssignments() {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      if (!values.default) throw new Error("请选择默认模型。");
      await setModelAssignments({ assignments: values });
      setDirty(false);
      setSaved(true);
      await refresh();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setError(null);
    try {
      await deleteModelConfig(deleting.id);
      setDeleting(null);
      await refresh();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function test(id: string) {
    setTesting(id);
    setError(null);
    try {
      const result = await testModelConfig({
        id,
      });
      if (!result.ok) setError(new Error(result.message));
      await refresh();
    } catch (e) {
      setError(e);
    } finally {
      setTesting("");
    }
  }
  return (
    <>
      <div className="row between mb16">
        <h2>模型配置</h2>
        <button
          className="btn btn-primary btn-sm"
          onClick={() => {
            setError(null);
            setEditing(null);
          }}
        >
          <Plus size={15} />
          新增模型
        </button>
      </div>
      <p className="small muted mb16">
        接入 OpenAI 兼容 API 或本地 Ollama。模型配置只返回 Key
        尾号，改动默认对新面试生效。
      </p>
      <ErrorMessage error={error || providers.error || assignments.error} />
      {providers.isPending ? (
        <Loading />
      ) : (
        <section className="card">
          {providers.data?.items.length ? (
            providers.data.items.map((provider) => (
              <div className="model-row" key={provider.id}>
                <div className="row between">
                  <div className="grow">
                    <div className="row">
                      <b>{provider.name}</b>
                      {assignments.data?.assignments.default ===
                        provider.id && (
                        <span className="badge badge-primary">默认</span>
                      )}
                      <span className="badge badge-outline">
                        v{provider.version}
                      </span>
                    </div>
                    <p className="small muted mt4">
                      {provider.model} ·{" "}
                      {provider.api_key_last4
                        ? `Key 尾号 ${provider.api_key_last4}`
                        : "未填写 Key"}
                    </p>
                    <p
                      className="hint mt4"
                      style={{ overflowWrap: "anywhere" }}
                    >
                      {provider.base_url}
                    </p>
                  </div>
                  <div className="row">
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={() => test(provider.id)}
                      disabled={testing === provider.id}
                    >
                      <Zap size={14} />
                      {testing === provider.id ? "测试中…" : "测试"}
                    </button>
                    <button
                      className="btn btn-ghost btn-icon btn-sm"
                      aria-label={`编辑 ${provider.name}`}
                      onClick={() => setEditing(provider)}
                    >
                      <Edit3 size={15} />
                    </button>
                    <button
                      className="btn btn-ghost btn-icon btn-sm bad"
                      aria-label={`删除 ${provider.name}`}
                      onClick={() => {
                        setError(null);
                        setDeleting(provider);
                      }}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
                <div className="row mt12">
                  <span
                    className={`badge ${provider.last_test?.ok ? "badge-success" : provider.last_test ? "badge-danger" : "badge-warning"}`}
                  >
                    {provider.last_test
                      ? provider.last_test.ok
                        ? `连接通过 · ${provider.last_test.latency_ms} ms`
                        : "连接失败"
                      : "尚未测试"}
                  </span>
                  {provider.last_test?.tested_at && (
                    <span className="hint">
                      {displayDate(provider.last_test.tested_at, true)}
                    </span>
                  )}
                </div>
                {provider.last_test?.ok && (
                  <p className="hint mt4">
                    结构化输出{" "}
                    {provider.last_test.supports_json ? "可用" : "未通过"} ·
                    流式输出{" "}
                    {provider.last_test.supports_streaming ? "可用" : "未通过"}
                  </p>
                )}
              </div>
            ))
          ) : (
            <Empty
              title="添加你的第一个模型"
              description="填好 Base URL、API Key 和模型名，测试连接后开始练习。"
            >
              <button
                className="btn btn-primary"
                onClick={() => setEditing(null)}
              >
                新增模型
              </button>
            </Empty>
          )}
        </section>
      )}
      <section className="card mt24">
        <div className="card-head">
          <h2>任务分配</h2>
          {dirty && <span className="badge badge-warning">有未保存的修改</span>}
        </div>
        <div className="card-body">
          <p className="small muted">
            未单独指定的任务使用默认模型。面试官建议选响应快的模型，报告建议选能力强的模型。
          </p>
          <div className="assignment-grid">
            <label className="label" htmlFor="assignment-default">
              默认模型
            </label>
            <select
              id="assignment-default"
              className="select"
              value={values.default || ""}
              onChange={(e) => {
                setValues((v) => ({ ...v, default: e.target.value || null }));
                setDirty(true);
                setSaved(false);
              }}
            >
              <option value="">请选择默认模型</option>
              {providers.data?.items.map((provider) => (
                <option value={provider.id} key={provider.id}>
                  {provider.name} · {provider.model}
                </option>
              ))}
            </select>
          </div>
          <details className="mt16">
            <summary className="link-btn small">高级任务分配</summary>
            {(["interviewer", "judge", "reporter", "parser"] as const).map(
              (task) => (
                <div className="assignment-grid" key={task}>
                  <label className="label" htmlFor={`assignment-${task}`}>
                    {
                      {
                        interviewer: "面试官",
                        judge: "单轮评估",
                        reporter: "报告",
                        parser: "简历 / JD 解析",
                      }[task]
                    }
                  </label>
                  <select
                    id={`assignment-${task}`}
                    className="select"
                    value={values[task] || ""}
                    onChange={(e) => {
                      setValues((v) => ({
                        ...v,
                        [task]: e.target.value || null,
                      }));
                      setDirty(true);
                      setSaved(false);
                    }}
                  >
                    <option value="">使用默认模型</option>
                    {providers.data?.items.map((provider) => (
                      <option value={provider.id} key={provider.id}>
                        {provider.name} · {provider.model}
                      </option>
                    ))}
                  </select>
                </div>
              ),
            )}
          </details>
          <div className="row end mt24">
            {saved && (
              <span className="save-status" role="status">
                任务分配已保存
              </span>
            )}
            <button
              className="btn btn-primary"
              disabled={busy}
              onClick={saveAssignments}
            >
              {busy ? "正在保存…" : "保存任务分配"}
            </button>
          </div>
          <p className="hint mt12">
            仅影响新面试。故障等待中的面试可以通过恢复操作显式选择新版本。
          </p>
        </div>
      </section>
      <Modal
        open={editing !== undefined}
        onOpenChange={(open) => !open && setEditing(undefined)}
        title={editing ? "编辑模型" : "新增模型"}
        description="兼容 OpenAI Chat Completions 的接口均可接入。"
      >
        <ModelForm
          key={editing?.id || "new"}
          existing={editing || undefined}
          onSaved={async () => {
            setEditing(undefined);
            await refresh();
          }}
        />
      </Modal>
      <ConfirmModal
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="删除模型配置？"
        description="被任务分配或活动面试使用的配置不能删除，请先调整分配或完成面试。"
        confirmText="删除模型配置"
        onConfirm={remove}
        busy={busy}
        error={error}
      />
    </>
  );
}
