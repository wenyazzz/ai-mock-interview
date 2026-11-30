"use client";
import { listModelConfigs } from "@/modules/model_config/api";
import { retryResume } from "@/modules/resumes/api";

import type { Resume } from "@/modules/resumes/types";
import { ErrorMessage, Modal } from "@/shared/components/ui";
import { type Page } from "@/shared/types";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

export function ResumeRetryActions({
  resumeId,
  disabled = false,
  returnTo,
  onRetried,
}: {
  resumeId: string;
  disabled?: boolean;
  returnTo?: string;
  onRetried?: (resume: Resume) => void;
}) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [modelId, setModelId] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const [error, setError] = useState<unknown>();
  const providers = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
    enabled: open,
  });
  const choices =
    providers.data?.items.filter((provider) => provider.last_test?.ok) || [];

  async function retry(selectedModel?: string) {
    if (inFlight.current || disabled) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      const result = await retryResume(
        resumeId,
        selectedModel ? { model_config_id: selectedModel } : {},
      );
      client.setQueryData<Resume>(["resumes", resumeId], result);
      client.setQueryData<Page<Resume>>(["resumes"], (previous) =>
        previous
          ? {
              ...previous,
              items: previous.items.map((resume) =>
                resume.id === resumeId ? result : resume,
              ),
            }
          : previous,
      );
      setOpen(false);
      onRetried?.(result);
      await Promise.all([
        client.invalidateQueries({
          queryKey: ["resumes", resumeId],
          exact: true,
        }),
        client.invalidateQueries({ queryKey: ["resumes"], exact: true }),
      ]);
    } catch (failure) {
      setError(failure);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  const configureHref = `/settings?tab=models${returnTo ? `&returnTo=${encodeURIComponent(returnTo)}` : ""}`;
  return (
    <div className="mt16">
      <div className="row wrap">
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={disabled || busy}
          onClick={() => void retry()}
        >
          {busy ? (
            <LoaderCircle className="spin" size={15} />
          ) : (
            <RefreshCw size={15} />
          )}
          {busy ? "正在重新解析…" : "重新解析"}
        </button>
        <button
          type="button"
          className="btn btn-outline btn-sm"
          disabled={disabled || busy}
          onClick={() => {
            setError(null);
            setModelId("");
            setOpen(true);
          }}
        >
          更换解析模型
        </button>
      </div>
      <p className="hint mt8">
        使用已保存的原文件重新解析，无需再次上传。简历解析不需要
        Embedding（向量模型）。
      </p>
      <p className="hint mt4">
        模型超时时可以重试或更换测试通过的模型。若文件是扫描件或缺少可识别文字，请上传文字版简历。
      </p>
      {!open && (
        <div className="mt8">
          <ErrorMessage error={error} />
        </div>
      )}
      <Modal
        open={open}
        onOpenChange={(value) => {
          if (!busy) setOpen(value);
        }}
        title="更换简历解析模型"
        description="使用原文件和新选择的解析模型再次处理。不会新增简历，也不会影响已创建面试的输入快照。"
      >
        <div className="field">
          <label className="label" htmlFor={`resume-parser-${resumeId}`}>
            解析模型
          </label>
          <select
            id={`resume-parser-${resumeId}`}
            className="select"
            value={modelId}
            disabled={busy || providers.isPending}
            onChange={(event) => setModelId(event.target.value)}
          >
            <option value="">请选择测试通过的模型</option>
            {choices.map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name} · {provider.model}
                {provider.last_test?.supports_json
                  ? " · JSON 测试通过"
                  : " · 需确认 JSON 输出"}
              </option>
            ))}
          </select>
          <span className="hint">
            解析模型需要能输出有效 JSON。这里只列出连接测试通过的配置。
          </span>
        </div>
        {providers.isPending && (
          <p className="hint" role="status">
            正在读取模型配置…
          </p>
        )}
        {!providers.isPending && !choices.length && (
          <p className="hint">还没有测试通过的模型，先添加模型并测试连接。</p>
        )}
        <ErrorMessage
          error={providers.error}
          retry={() => providers.refetch()}
        />
        <ErrorMessage error={error} />
        <div className="row between wrap mt24">
          <Link href={configureHref} className="btn btn-outline btn-sm">
            去模型设置
          </Link>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || !modelId}
            onClick={() => void retry(modelId)}
          >
            {busy && <LoaderCircle className="spin" size={15} />}
            {busy ? "正在重新解析…" : "使用此模型重新解析"}
          </button>
        </div>
      </Modal>
    </div>
  );
}
