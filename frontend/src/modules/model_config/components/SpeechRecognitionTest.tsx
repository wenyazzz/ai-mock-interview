"use client";
import { transcribeSpeech } from "@/modules/model_config/api";

import type { SpeechSettingsInput } from "@/modules/model_config/types";
import { Microphone } from "@/shared/audio/browser";
import { ErrorMessage } from "@/shared/components/ui";
import { LoaderCircle, Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function SpeechRecognitionTest({
  settings,
}: {
  settings: SpeechSettingsInput;
}) {
  const [state, setState] = useState<
    "idle" | "preparing" | "recording" | "transcribing"
  >("idle");
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>();
  const microphone = useRef<Microphone | null>(null);
  const controller = useRef<AbortController | null>(null);
  const recordingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      controller.current?.abort();
      if (recordingTimer.current) clearTimeout(recordingTimer.current);
      microphone.current?.release();
    },
    [
      settings.asr_base_url,
      settings.asr_config_id,
      settings.asr_api_key,
      settings.asr_model,
    ],
  );

  async function start() {
    if (controller.current) return;
    setText("");
    setError(null);
    setState("preparing");
    const next = new AbortController();
    controller.current = next;
    const mic = new Microphone();
    microphone.current = mic;
    next.signal.addEventListener(
      "abort",
      () => {
        if (recordingTimer.current) clearTimeout(recordingTimer.current);
        mic.release();
        if (controller.current === next) {
          controller.current = null;
          setState("idle");
        }
      },
      { once: true },
    );
    try {
      await mic.prepare(
        () => {},
        () => next.abort(),
      );
      next.signal.throwIfAborted();
      mic.startRecording();
      setState("recording");
      recordingTimer.current = setTimeout(() => {
        next.abort();
        mic.release();
        setState("idle");
        setError(new Error("录音测试已达到 30 秒，请重新录制一段较短的语音。"));
      }, 30_000);
    } catch (failure) {
      mic.release();
      setState("idle");
      if (!next.signal.aborted) setError(failure);
      if (controller.current === next) controller.current = null;
    }
  }
  async function transcribe() {
    const next = controller.current;
    if (!next || next.signal.aborted) return;
    if (recordingTimer.current) clearTimeout(recordingTimer.current);
    setState("transcribing");
    try {
      const recording = await microphone.current?.stopRecording();
      microphone.current?.release();
      if (!recording) throw new Error("没有获取到录音，请检查麦克风后重试。");
      const extension = recording.blob.type.includes("mp4")
        ? "mp4"
        : recording.blob.type.includes("ogg")
          ? "ogg"
          : "webm";
      const result = await transcribeSpeech(
        {
          file: recording.blob,
          fileName: `speech-test.${extension}`,
          model: settings.asr_model,
          ...(settings.asr_base_url ? { base_url: settings.asr_base_url } : {}),
          ...(!settings.asr_base_url && settings.asr_config_id
            ? { config_id: settings.asr_config_id }
            : {}),
          ...(settings.asr_api_key ? { api_key: settings.asr_api_key } : {}),
        },
        { signal: next.signal },
      );
      next.signal.throwIfAborted();
      setText(result.text);
    } catch (failure) {
      if (!next.signal.aborted) setError(failure);
    } finally {
      if (controller.current === next) {
        setState("idle");
        controller.current = null;
      }
    }
  }
  const configured =
    !!(settings.asr_base_url || settings.asr_config_id) &&
    !!settings.asr_model.trim();
  return (
    <div className="speech-test">
      <div className="row wrap">
        <button
          className="btn btn-outline btn-sm"
          type="button"
          disabled={
            !configured || state === "transcribing" || state === "preparing"
          }
          onClick={() => void (state === "recording" ? transcribe() : start())}
        >
          {state === "transcribing" || state === "preparing" ? (
            <LoaderCircle className="spin" size={16} />
          ) : state === "recording" ? (
            <Square size={16} />
          ) : (
            <Mic size={16} />
          )}
          {state === "transcribing"
            ? "正在识别…"
            : state === "preparing"
              ? "正在开启麦克风…"
              : state === "recording"
                ? "结束录音并识别"
                : "录音测试识别"}
        </button>
        <span className="hint" role="status">
          {state === "recording"
            ? "正在录音，请说一段中文，最多 30 秒。"
            : "录音只用于本次测试，不保存在面试记录中。"}
        </span>
      </div>
      {text && (
        <p className="speech-test-result" role="status">
          识别结果：{text}
        </p>
      )}
      <ErrorMessage error={error} />
    </div>
  );
}
