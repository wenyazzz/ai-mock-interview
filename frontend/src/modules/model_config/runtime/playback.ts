import {
  playSpeechStream,
  supportsStreamPlayback,
} from "@/modules/model_config/runtime/stream";
import type {
  SpeechPlaybackArguments,
  SpeechTransport,
  SynthesizeSpeechInput,
} from "@/modules/model_config/types";
import { speakText, speechCapabilities } from "@/shared/audio/browser";

export const speechPreviewText =
  "你好，我们会围绕你的经历和目标岗位展开面试。你可以慢慢思考，再告诉我你的思路。";

/** Shared by settings, device checks and the actual interviewer playback. */
export async function runSpeechPlayback(
  transport: SpeechTransport,
  ...[
    text,
    settings,
    signal,
    onFinished,
    onError,
    isCurrent = () => true,
    onStarted,
    onBuffering,
    interviewId,
  ]: SpeechPlaybackArguments
): Promise<void> {
  signal.throwIfAborted();
  if (settings.tts === "disabled") {
    onFinished();
    return;
  }
  if (settings.tts === "browser") {
    if (!speechCapabilities().synthesis)
      throw new Error("当前浏览器不支持播报，请在语音设置中选择服务端语音。");
    let cancel = () => {};
    const finish = () => {
      signal.removeEventListener("abort", cancel);
      onFinished();
    };
    const cancelSpeech = onStarted
      ? speakText(text, finish, settings.browser_voice || "default", onStarted)
      : speakText(text, finish, settings.browser_voice || "default");
    cancel = () => {
      cancelSpeech();
      finish();
    };
    signal.addEventListener("abort", cancel, { once: true });
    return;
  }

  const body: SynthesizeSpeechInput = interviewId
    ? { text, interview_id: interviewId }
    : {
        text,
        ...(settings.tts === "edge"
          ? { provider: "edge", voice: settings.edge_voice }
          : {
              ...(!settings.tts_base_url && settings.tts_config_id
                ? { config_id: settings.tts_config_id }
                : {}),
              ...(settings.tts_base_url
                ? { base_url: settings.tts_base_url }
                : {}),
              ...(settings.tts_api_key
                ? { api_key: settings.tts_api_key }
                : {}),
              model: settings.tts_model,
              voice: settings.tts_voice,
            }),
        speed: settings.tts_speed ?? 1,
      };
  if (settings.tts_streaming && supportsStreamPlayback()) {
    try {
      let completed = false;
      await playSpeechStream(
        (signal) => transport.stream(body, signal),
        signal,
        isCurrent,
        () => onStarted?.(),
        () => {
          completed = true;
          onFinished();
        },
        () => onBuffering?.(),
        onError,
      );
      if (!completed) signal.throwIfAborted();
      return;
    } catch (error) {
      if (signal.aborted || !isCurrent()) throw error;
      if (
        error &&
        typeof error === "object" &&
        "playbackStarted" in error &&
        error.playbackStarted
      ) {
        onError?.(new Error("语音连接中断，完整问题仍可阅读"));
        return;
      }
      // The configured provider is reused; another service is never selected silently.
      onBuffering?.();
    }
  }
  const blob = await transport.synthesize(body, signal);
  signal.throwIfAborted();
  if (!isCurrent()) throw new DOMException("旧问题的语音已取消", "AbortError");
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
    URL.revokeObjectURL(url);
    onFinished();
  };
  const cancel = () => {
    audio.pause();
    finish();
  };
  const fail = () => {
    onError?.(
      new Error("浏览器无法播放这段音频，请检查服务端返回的音频格式。"),
    );
    finish();
  };
  const timer = setTimeout(() => {
    audio.pause();
    finish();
  }, 60_000);
  audio.onended = finish;
  audio.onerror = fail;
  audio.onplaying = () => {
    if (isCurrent()) onStarted?.();
  };
  audio.onwaiting = () => {
    if (isCurrent()) onBuffering?.();
  };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    await audio.play();
  } catch (error) {
    finish();
    throw error;
  }
}
