"use client";
import {
  createModelConfig,
  updateModelConfig,
} from "@/modules/model_config/api";

import {
  listModelPresets,
  setModelAssignments,
  testModelConfig,
} from "@/modules/model_config/api";

import { ModelPicker } from "@/modules/model_config/components/ModelPicker";
import type { ModelDiscoverySource } from "@/modules/model_config/hooks/model-discovery";
import type { ConnectionTest, Provider } from "@/modules/model_config/types";
import { ErrorMessage } from "@/shared/components/ui";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, LoaderCircle, Zap } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { z } from "zod";

const modelSchema = z.object({
  name: z.string().trim().min(1, "请填写配置名称").max(100),
  preset: z.enum([
    "custom",
    "lmstudio",
    "openai",
    "deepseek",
    "qwen",
    "zhipu",
    "moonshot",
    "ollama",
    "mock",
  ]),
  base_url: z
    .string()
    .trim()
    .url("请输入以 http:// 或 https:// 开头的地址")
    .refine(
      (v) => /^https?:\/\//.test(v),
      "请输入以 http:// 或 https:// 开头的地址",
    ),
  api_key: z.string(),
  model: z.string().trim().min(1, "请填写模型名").max(100),
  context_window: z
    .number()
    .min(1024, "上下文长度至少 1024")
    .max(2_000_000, "上下文长度最多 2000000")
    .nullable(),
});
type ModelInput = z.infer<typeof modelSchema>;
type TestedConnection = ConnectionTest & { test_token?: string };

export function ModelForm({
  existing,
  onSaved,
  initializeDefault = false,
  submitText = "保存模型配置",
}: {
  existing?: Provider;
  onSaved: (provider: Provider) => void | Promise<void>;
  initializeDefault?: boolean;
  submitText?: string;
}) {
  const presets = useQuery({
    queryKey: ["model-presets"],
    queryFn: () => listModelPresets(),
  });
  const [form, setForm] = useState<ModelInput>({
    name: existing?.name || "默认模型",
    preset: modelSchema.shape.preset.safeParse(existing?.preset).success
      ? modelSchema.shape.preset.parse(existing!.preset)
      : "custom",
    base_url: existing?.base_url || "",
    api_key: "",
    model: existing?.model || "",
    context_window: existing?.context_window || null,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>();
  const [test, setTest] = useState<TestedConnection | null>(
    existing?.last_test || null,
  );
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const testGeneration = useRef(0);
  const testRequest = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      testGeneration.current += 1;
      testRequest.current?.abort();
    },
    [],
  );
  function changeFields(values: Partial<ModelInput>) {
    testGeneration.current += 1;
    testRequest.current?.abort();
    setTesting(false);
    setForm((previous) => ({ ...previous, ...values }));
    setTest(null);
    setError(null);
    setErrors((previous) => ({
      ...previous,
      ...Object.fromEntries(Object.keys(values).map((key) => [key, ""])),
    }));
  }
  function change<K extends keyof ModelInput>(key: K, value: ModelInput[K]) {
    changeFields({ [key]: value });
  }
  function validate() {
    const result = modelSchema.safeParse(form);
    if (!result.success) {
      setErrors(
        Object.fromEntries(
          result.error.issues.map((issue) => [issue.path[0], issue.message]),
        ),
      );
      return null;
    }
    setErrors({});
    return result.data;
  }
  async function testConnection() {
    const input = validate();
    if (!input) return;
    testRequest.current?.abort();
    const request = new AbortController();
    testRequest.current = request;
    const attempt = ++testGeneration.current;
    setTesting(true);
    setTest(null);
    setError(null);
    try {
      const result = await testModelConfig(
        {
          ...input,
          ...(existing ? { id: existing.id } : {}),
        },
        { signal: request.signal },
      );
      if (!request.signal.aborted && attempt === testGeneration.current)
        setTest(result);
    } catch (e) {
      if (!request.signal.aborted && attempt === testGeneration.current)
        setError(e);
    } finally {
      if (attempt === testGeneration.current) setTesting(false);
    }
  }
  const source: ModelDiscoverySource = {
    ...(existing ? { id: existing.id } : {}),
    preset: form.preset,
    base_url: form.base_url,
    api_key: form.api_key,
  };
  async function save(event: React.FormEvent) {
    event.preventDefault();
    const input = validate();
    if (!input) return;
    if (initializeDefault && !test?.ok) {
      setError(new Error("请先测试连接通过，或选择稍后配置。"));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const provider = await (existing
        ? updateModelConfig(existing.id, {
            ...input,
            ...(test?.test_token ? { test_token: test.test_token } : {}),
          })
        : createModelConfig({
            ...input,
            ...(test?.test_token ? { test_token: test.test_token } : {}),
          }));
      if (initializeDefault)
        await setModelAssignments({
          assignments: {
            default: provider.id,
            interviewer: null,
            judge: null,
            reporter: null,
            parser: null,
          },
        });
      await onSaved(provider);
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  }
  return (
    <form onSubmit={save} noValidate>
      <div className="model-fields">
        <div className="field wide">
          <label className="label" htmlFor="model-preset">
            服务商预设
          </label>
          <select
            id="model-preset"
            className="select"
            value={form.preset}
            onChange={(e) => {
              const preset = presets.data?.items.find(
                (p) => p.id === e.target.value,
              );
              if (e.target.value === "custom")
                changeFields({ preset: "custom" });
              else if (preset)
                changeFields({
                  preset: modelSchema.shape.preset.parse(preset.id),
                  base_url: preset.base_url,
                  model: "",
                  context_window: null,
                });
            }}
          >
            <option value="custom">自定义服务（任意兼容地址）</option>
            {presets.data?.items
              .filter((p) => p.id !== "custom")
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
          </select>
          <span className="hint">
            预设只是快捷填地址。可以直接填写自己的云端、内网或本地模型服务。
          </span>
        </div>
        <div className="field wide">
          <label className="label" htmlFor="model-name">
            配置名称
          </label>
          <input
            className="input"
            id="model-name"
            value={form.name}
            onChange={(e) => change("name", e.target.value)}
          />
          {errors.name && <span className="err">{errors.name}</span>}
        </div>
        <div className="field wide">
          <label className="label" htmlFor="base-url">
            Base URL
          </label>
          <input
            className="input"
            id="base-url"
            value={form.base_url}
            onChange={(e) => change("base_url", e.target.value)}
            placeholder="http://localhost:1234 或 https://你的服务地址"
          />
          {errors.base_url && <span className="err">{errors.base_url}</span>}
          <span className="hint">
            填写服务根地址或 /v1 地址，获取模型列表时会识别兼容路径。
          </span>
        </div>
        <div className="field wide">
          <label className="label" htmlFor="model-key">
            API Key{" "}
            {existing?.api_key_last4 && (
              <span className="muted">
                · 已保存尾号 {existing.api_key_last4}
              </span>
            )}
          </label>
          <input
            className="input"
            id="model-key"
            type="password"
            autoComplete="off"
            value={form.api_key}
            onChange={(e) => change("api_key", e.target.value)}
            placeholder={
              existing ? "留空保留已保存的 Key" : "不需要密钥的本地服务可留空"
            }
          />
          <span className="hint">密钥由后端加密保存，页面只显示后 4 位。</span>
        </div>
        <div className="wide">
          <ModelPicker
            id="model-id"
            label="模型名"
            value={form.model}
            source={source}
            onChange={(model, entry) => {
              const context = entry?.context_window;
              changeFields({
                model,
                ...(typeof context === "number" && context >= 1024
                  ? { context_window: Math.min(2_000_000, Math.floor(context)) }
                  : {}),
              });
            }}
            onResolved={(catalog) => {
              if (catalog.base_url !== form.base_url)
                change("base_url", catalog.base_url);
            }}
          />
          {errors.model && <span className="err">{errors.model}</span>}
        </div>
        <div className="field">
          <label className="label" htmlFor="context-window">
            上下文长度（选填）
          </label>
          <input
            className="input"
            id="context-window"
            type="number"
            min={1024}
            max={2_000_000}
            value={form.context_window ?? ""}
            placeholder="使用模型默认值"
            onChange={(e) =>
              change(
                "context_window",
                e.target.value ? Number(e.target.value) : null,
              )
            }
          />
          {errors.context_window && (
            <span className="err">{errors.context_window}</span>
          )}
        </div>
      </div>
      <ErrorMessage error={presets.error} retry={() => presets.refetch()} />
      <ErrorMessage error={error} />
      {test && (
        <div
          className={`alert ${test.ok ? "alert-success" : "alert-danger"} mt12`}
          role="status"
        >
          <CheckCircle2 size={18} />
          <div>
            <b>
              {test.ok ? `连接成功 · ${test.latency_ms} ms` : "连接测试失败"}
            </b>
            <p className="small mt4">{test.message}</p>
            {test.ok && (
              <p className="small mt4">
                结构化输出：{test.supports_json ? "可用" : "未通过"} ·
                流式输出：{test.supports_streaming ? "可用" : "未通过"}
              </p>
            )}
          </div>
        </div>
      )}
      <div className="row end mt24">
        <button
          className="btn btn-outline"
          type="button"
          onClick={testConnection}
          disabled={testing || saving}
        >
          {testing ? (
            <LoaderCircle size={16} className="spin" />
          ) : (
            <Zap size={16} />
          )}
          {testing ? "正在测试…" : "测试连接"}
        </button>
        <button
          className="btn btn-primary"
          type="submit"
          disabled={testing || saving}
        >
          {saving && <LoaderCircle size={16} className="spin" />}
          {submitText}
        </button>
      </div>
    </form>
  );
}
