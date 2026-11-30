"use client";
import {
  getSpeechSettings,
  listModelConfigs,
  listVoices,
  setSpeechSettings,
} from "@/modules/model_config/api";

import { speechPreviewSource } from "@/modules/model_config/api";
import { ModelPicker } from "@/modules/model_config/components/ModelPicker";
import "@/modules/model_config/components/speech.css";
import { SpeechRecognitionTest } from "@/modules/model_config/components/SpeechRecognitionTest";
import type {
  Provider,
  SpeechSettings,
  SpeechSettingsInput,
} from "@/modules/model_config/types";
import { ErrorMessage, Loading } from "@/shared/components/ui";
import { useAudioPreview } from "@/shared/hooks/useAudioPreview";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";

type Kind = "asr" | "tts";
const title = { asr: "语音识别", tts: "面试官播报" };

function useBrowserVoices() {
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    if (!("speechSynthesis" in window)) return;
    const update = () =>
      setVoices(
        window.speechSynthesis
          .getVoices()
          .filter((voice) => voice.lang.startsWith("zh")),
      );
    const frame = requestAnimationFrame(update);
    window.speechSynthesis.addEventListener("voiceschanged", update);
    return () => {
      cancelAnimationFrame(frame);
      window.speechSynthesis.removeEventListener("voiceschanged", update);
    };
  }, []);
  return voices;
}

export function SpeechPanel() {
  const client = useQueryClient();
  const result = useQuery({
    queryKey: ["speech-settings"],
    queryFn: () => getSpeechSettings(),
  });
  const providers = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
  });
  const voices = useQuery({
    queryKey: ["voices"],
    queryFn: () => listVoices({}),
  });
  const [draft, setDraft] = useState<SpeechSettingsInput | null>(null);
  const neuralVoices = useQuery({
    queryKey: ["voices", "edge"],
    queryFn: () => listVoices({ provider: "edge" }),
    enabled: (draft ?? result.data)?.tts === "edge",
    staleTime: 3_600_000,
  });
  const browserVoices = useBrowserVoices();
  const form = draft ?? result.data;
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const { previewing, previewError, preview, stop } = useAudioPreview(
    speechPreviewSource(form),
  );
  function update(values: Partial<SpeechSettingsInput>) {
    if (form) setDraft((previous) => ({ ...(previous ?? form), ...values }));
    stop();
    setError(null);
    setSaved(false);
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!form) return;
    setError(null);
    setSaved(false);
    for (const kind of ["asr", "tts"] as const) {
      if (form[kind] !== "openai") continue;
      if (!form[`${kind}_base_url`] && !form[`${kind}_config_id`]) {
        setError(
          new Error(
            `请为${title[kind]}填写独立服务地址，或选择一个已保存的连接。`,
          ),
        );
        return;
      }
      if (!form[`${kind}_model`].trim()) {
        setError(new Error(`请先选择${title[kind]}模型。`));
        return;
      }
    }
    if (form.tts === "openai" && !form.tts_voice.trim()) {
      setError(new Error("请选择音色，或填写供应商支持的音色 ID。"));
      return;
    }
    if (
      !Number.isFinite(form.tts_speed) ||
      form.tts_speed < 0.25 ||
      form.tts_speed > 4
    ) {
      setError(new Error("语速需要在 0.25 到 4 之间。"));
      return;
    }
    setBusy(true);
    stop();
    try {
      const value = await setSpeechSettings(form);
      client.setQueryData(["speech-settings"], value);
      setDraft(value);
      setSaved(true);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  if (!form)
    return result.error ? (
      <ErrorMessage error={result.error} retry={() => void result.refetch()} />
    ) : (
      <Loading />
    );
  return (
    <>
      <h2 className="settings-title">语音设置</h2>
      <p className="muted small mb16">
        识别与你说的话、合成面试官的声音可以分别配置，独立于聊天模型。
      </p>
      <form onSubmit={save} noValidate>
        <fieldset className="speech-fieldset" disabled={busy}>
          <section className="card card-pad mb16">
            <h3 className="mb16">交流方式</h3>
            <label className="row mb12">
              <input
                type="checkbox"
                checked={form.conservative_turn_end !== false}
                onChange={(e) =>
                  update({ conservative_turn_end: e.target.checked })
                }
              />
              停顿时检查字幕是否稳定，未说完时继续等待
            </label>
            <label className="row mb12">
              <input
                type="checkbox"
                checked={form.tts_streaming !== false}
                onChange={(e) => update({ tts_streaming: e.target.checked })}
              />
              在设备支持时提前播放已批准问题的音频
            </label>
            <label className="row mb12">
              <input
                type="checkbox"
                checked={form.natural_interruption === true}
                onChange={(e) =>
                  update({ natural_interruption: e.target.checked })
                }
              />
              试用开口打断播报
            </label>
            <p className="hint">
              开口打断需要自定义识别服务、支持回声消除的麦克风和当前浏览器的音频处理能力。会保留约半秒开口缓冲；其他配置使用「跳过播报」。设备效果尚待实际校准。
            </p>
            <p className="hint mt8">
              浏览器和实时识别提供稳定字幕后可判断回答是否完整；整段识别使用设定的静音时间提交，也可手动结束。流式播报失败时使用同一服务的完整音频或显示问题文字。
            </p>
          </section>
          {(["asr", "tts"] as const).map((kind) => (
            <section
              className="card card-pad mb16"
              key={kind}
              aria-labelledby={`speech-title-${kind}`}
            >
              <h3 id={`speech-title-${kind}`} className="mb16">
                {title[kind]}
              </h3>
              <div className="field">
                <label className="label" htmlFor={`speech-${kind}`}>
                  处理方式
                </label>
                <select
                  id={`speech-${kind}`}
                  className="select"
                  value={form[kind]}
                  onChange={(event) =>
                    update({
                      [kind]: event.target.value as SpeechSettings[Kind],
                    })
                  }
                >
                  <option value="browser">浏览器自带</option>
                  {kind === "tts" && (
                    <option value="edge">微软在线神经语音 · 自然中文</option>
                  )}
                  <option value="openai">自定义语音服务（本地或云端）</option>
                  <option value="disabled">关闭</option>
                </select>
              </div>
              {kind === "asr" && form.asr === "openai" && (
                <>
                  <div className="field">
                    <label className="label" htmlFor="asr-transport">
                      识别传输方式
                    </label>
                    <select
                      id="asr-transport"
                      className="select"
                      value={form.asr_transport || "batch"}
                      onChange={(event) =>
                        update({
                          asr_transport: event.target.value as
                            "batch" | "realtime",
                        })
                      }
                    >
                      <option value="batch">完整录音转写</option>
                      <option value="realtime">
                        OpenAI Realtime 转写协议（GA）
                      </option>
                    </select>
                  </div>
                  {form.asr_transport === "realtime" && (
                    <div className="field">
                      <label className="label" htmlFor="asr-realtime-model">
                        实时转写模型
                      </label>
                      <input
                        id="asr-realtime-model"
                        className="input"
                        value={
                          form.asr_realtime_model || "gpt-4o-mini-transcribe"
                        }
                        maxLength={100}
                        onChange={(event) =>
                          update({ asr_realtime_model: event.target.value })
                        }
                      />
                      <p className="hint">
                        所选地址须支持 /realtime?intent=transcription、GA
                        session.update 和 24 kHz
                        PCM。字幕稳定后再判断回答是否结束。连接失败会保留录音，不会更换服务；需要手动选择重试完整录音或使用文字。
                      </p>
                    </div>
                  )}
                </>
              )}
              {form[kind] === "browser" &&
                (kind === "asr" ? (
                  <p className="hint">
                    使用浏览器的语音识别，可能需要连接浏览器厂商的在线服务。想使用本地模型，可以切换到自定义语音服务。
                  </p>
                ) : (
                  <div className="field">
                    <div className="alert alert-info mb16">
                      当前使用浏览器默认声音。需要更自然的中文，可以在处理方式中选择微软在线神经语音，无需填写
                      Key。
                    </div>
                    <label className="label" htmlFor="browser-voice">
                      浏览器音色
                    </label>
                    <select
                      className="select"
                      id="browser-voice"
                      value={form.browser_voice}
                      onChange={(event) =>
                        update({ browser_voice: event.target.value })
                      }
                    >
                      <option value="default">系统默认中文音色</option>
                      {form.browser_voice !== "default" &&
                        !browserVoices.some(
                          (voice) =>
                            voice.name === form.browser_voice ||
                            voice.voiceURI === form.browser_voice,
                        ) && (
                          <option value={form.browser_voice}>
                            {form.browser_voice}（此设备暂不可用）
                          </option>
                        )}
                      {browserVoices.map((voice) => (
                        <option key={voice.voiceURI} value={voice.voiceURI}>
                          {voice.name} · {voice.lang}
                        </option>
                      ))}
                    </select>
                    <span className="hint">
                      当前使用系统和浏览器自带的声音。声音自然度取决于设备；可以切换到自定义语音服务，选择专门的合成模型。
                    </span>
                  </div>
                ))}
              {form[kind] === "openai" && (
                <SpeechServiceFields
                  kind={kind}
                  form={form}
                  providers={providers.data?.items ?? []}
                  update={update}
                />
              )}
              {form[kind] === "openai" && kind === "tts" && (
                <div className="speech-grid">
                  <div className="field">
                    <label className="label" htmlFor="tts-voice">
                      音色
                    </label>
                    <select
                      className="select"
                      id="tts-voice"
                      value={
                        voices.data?.items.some(
                          (voice) => voice.id === form.tts_voice,
                        )
                          ? form.tts_voice
                          : "custom"
                      }
                      onChange={(event) =>
                        update({
                          tts_voice:
                            event.target.value === "custom"
                              ? ""
                              : event.target.value,
                        })
                      }
                    >
                      {(voices.data?.items ?? []).map((voice) => (
                        <option key={voice.id} value={voice.id}>
                          {voice.name}
                        </option>
                      ))}
                      <option value="custom">自定义音色 ID</option>
                    </select>
                    {!voices.data?.items.some(
                      (voice) => voice.id === form.tts_voice,
                    ) && (
                      <input
                        className="input mt8"
                        aria-label="自定义音色 ID"
                        value={form.tts_voice}
                        placeholder="填写供应商提供的音色 ID"
                        onChange={(event) =>
                          update({ tts_voice: event.target.value })
                        }
                      />
                    )}
                    <span className="hint">
                      常用音色的支持范围取决于供应商，可试听确认中文表现。
                    </span>
                  </div>
                  <div className="field">
                    <label className="label" htmlFor="tts-speed">
                      语速
                    </label>
                    <input
                      className="input"
                      type="number"
                      id="tts-speed"
                      min={0.25}
                      max={4}
                      step={0.05}
                      value={form.tts_speed}
                      onChange={(event) =>
                        update({ tts_speed: Number(event.target.value) })
                      }
                    />
                    <span className="hint">
                      1 为正常速度；0.9 稍慢，1.1 稍快。
                    </span>
                  </div>
                </div>
              )}
              {kind === "tts" && form.tts === "edge" && (
                <>
                  <p className="hint mb16">
                    使用 Microsoft 在线神经语音，无需申请 API
                    Key。问题文本会发送到微软语音服务，连接需要网络。
                  </p>
                  <div className="speech-grid">
                    <div className="field">
                      <label className="label" htmlFor="edge-voice">
                        神经音色
                      </label>
                      <select
                        id="edge-voice"
                        className="select"
                        value={form.edge_voice}
                        onChange={(event) =>
                          update({ edge_voice: event.target.value })
                        }
                      >
                        {(!neuralVoices.data?.items.length
                          ? [
                              {
                                id: "zh-CN-XiaoxiaoNeural",
                                name: "晓晓 · 女声 · 普通话",
                              },
                              {
                                id: "zh-CN-YunxiNeural",
                                name: "云希 · 男声 · 普通话",
                              },
                            ]
                          : neuralVoices.data.items
                        ).map((voice) => (
                          <option value={voice.id} key={voice.id}>
                            {voice.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label className="label" htmlFor="edge-speed">
                        语速
                      </label>
                      <input
                        id="edge-speed"
                        className="input"
                        type="number"
                        min={0.25}
                        max={4}
                        step={0.05}
                        value={form.tts_speed}
                        onChange={(event) =>
                          update({ tts_speed: Number(event.target.value) })
                        }
                      />
                      <span className="hint">0.95 稍慢，1 为正常速度。</span>
                    </div>
                  </div>
                  <ErrorMessage
                    error={neuralVoices.error}
                    retry={() => void neuralVoices.refetch()}
                  />
                </>
              )}
              {kind === "tts" && form.tts !== "disabled" && (
                <div className="speech-test">
                  <div className="row wrap">
                    <button
                      className="btn btn-outline"
                      type="button"
                      onClick={() => void preview()}
                      disabled={
                        form.tts === "openai" &&
                        (!(form.tts_base_url || form.tts_config_id) ||
                          !form.tts_model.trim() ||
                          !form.tts_voice.trim())
                      }
                    >
                      {previewing ? (
                        <LoaderCircle size={16} className="spin" />
                      ) : (
                        <Volume2 size={16} />
                      )}
                      {previewing ? "停止试听" : "试听当前声音"}
                    </button>
                    <span className="hint">
                      试听使用当前填写的配置，确认后再保存。
                    </span>
                  </div>
                  <ErrorMessage error={previewError} />
                </div>
              )}
              {kind === "asr" && form.asr === "openai" && (
                <>
                  <SpeechRecognitionTest settings={form} />
                  {form.asr_transport === "realtime" && (
                    <p className="hint">
                      录音测试验证同一服务的完整录音回退；实时连接在面试开始作答时建立。
                    </p>
                  )}
                </>
              )}
            </section>
          ))}
          <ErrorMessage error={error || result.error || providers.error} />
          <div className="row end mt24">
            {saved && (
              <span className="save-status" role="status">
                已保存
              </span>
            )}
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy && <LoaderCircle size={16} className="spin" />}
              保存语音设置
            </button>
          </div>
        </fieldset>
      </form>
    </>
  );
}

function SpeechServiceFields({
  kind,
  form,
  providers,
  update,
}: {
  kind: Kind;
  form: SpeechSettingsInput;
  providers: Provider[];
  update: (values: Partial<SpeechSettingsInput>) => void;
}) {
  const url = form[`${kind}_base_url`];
  const configId = form[`${kind}_config_id`];
  const provider = providers.find((item) => item.id === configId);
  const independent = !!url || !configId;
  return (
    <>
      <div className="field">
        <label className="label" htmlFor={`${kind}-connection`}>
          服务连接
        </label>
        <select
          id={`${kind}-connection`}
          className="select"
          value={independent ? "independent" : configId!}
          onChange={(event) =>
            update({
              [`${kind}_config_id`]:
                event.target.value === "independent"
                  ? null
                  : event.target.value,
              [`${kind}_base_url`]: null,
              [`${kind}_api_key`]: "",
            })
          }
        >
          <option value="independent">独立配置地址与密钥</option>
          {providers.map((item) => (
            <option key={item.id} value={item.id}>
              复用 {item.name} 的连接
            </option>
          ))}
        </select>
        <span className="hint">
          只复用服务地址和密钥，语音模型可以单独选择。
        </span>
      </div>
      {independent ? (
        <>
          <div className="field">
            <label className="label" htmlFor={`${kind}-base-url`}>
              Base URL
            </label>
            <input
              id={`${kind}-base-url`}
              className="input"
              value={url ?? ""}
              placeholder="http://localhost:8000/v1 或云端服务地址"
              onChange={(event) =>
                update({
                  [`${kind}_base_url`]: event.target.value,
                  [`${kind}_config_id`]: null,
                  [`${kind}_api_key`]: "",
                  [`${kind}_api_key_last4`]: "",
                })
              }
            />
            <span className="hint">
              支持 OpenAI
              兼容音频接口。识别服务需支持录音转写，播报服务需支持语音合成。
            </span>
          </div>
          <div className="field">
            <label className="label" htmlFor={`${kind}-api-key`}>
              API Key
              {form[`${kind}_api_key_last4`] && (
                <span className="muted">
                  {" "}
                  · 已保存尾号 {form[`${kind}_api_key_last4`]}
                </span>
              )}
            </label>
            <input
              id={`${kind}-api-key`}
              className="input"
              type="password"
              autoComplete="off"
              value={form[`${kind}_api_key`] ?? ""}
              onChange={(event) =>
                update({ [`${kind}_api_key`]: event.target.value })
              }
              placeholder={
                form[`${kind}_api_key_last4`]
                  ? "留空保留此地址的密钥"
                  : "无鉴权的本地服务可留空"
              }
            />
            <span className="hint">
              密钥加密保存；换供应商后请填写新的 Key，无需密钥的本地服务可留空。
            </span>
          </div>
        </>
      ) : (
        <p className="hint mb16">
          {provider?.base_url ?? "所选连接暂不可用，请重新选择。"}
          {provider?.api_key_last4
            ? ` · Key 尾号 ${provider.api_key_last4}`
            : " · 未配置 Key"}
        </p>
      )}
      <ModelPicker
        id={`${kind}-model`}
        label="音频模型"
        value={form[`${kind}_model`]}
        source={{
          ...(independent
            ? {
                preset: "custom",
                base_url: url || undefined,
                api_key: form[`${kind}_api_key`] || undefined,
                speech_kind: kind,
              }
            : { id: configId! }),
        }}
        onChange={(model) => update({ [`${kind}_model`]: model })}
        onResolved={(catalog) => {
          if (independent && catalog.base_url !== url)
            update({ [`${kind}_base_url`]: catalog.base_url });
        }}
      />
      <p className="hint mb16">
        从服务获取模型后，选择支持{kind === "asr" ? "语音识别" : "语音合成"}
        的模型。服务未提供模型列表时，可填写供应商提供的模型 ID。
      </p>
    </>
  );
}
