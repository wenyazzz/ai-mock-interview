import {
  request,
  requestBlob,
  requestResponse,
  withQuery,
  type RequestOptions,
} from "@/shared/request";
import { runSpeechPlayback, speechPreviewText } from "./runtime/playback";
import type * as T from "./types";

/** GET /api/v1/model-presets */
export function listModelPresets(
  options: RequestOptions = {},
): Promise<T.ListModelPresetsResult> {
  return request<T.ListModelPresetsResult>(`/model-presets`, {
    ...options,
    method: "GET",
  });
}

/** GET /api/v1/model-configs */
export function listModelConfigs(
  options: RequestOptions = {},
): Promise<T.ListModelConfigsResult> {
  return request<T.ListModelConfigsResult>(`/model-configs`, {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/model-configs */
export function createModelConfig(
  input: T.CreateModelConfigInput,
  options: RequestOptions = {},
): Promise<T.CreateModelConfigResult> {
  return request<T.CreateModelConfigResult>(`/model-configs`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** PATCH /api/v1/model-configs/{config_id} */
export function updateModelConfig(
  config_id: string,
  input: T.UpdateModelConfigInput,
  options: RequestOptions = {},
): Promise<T.UpdateModelConfigResult> {
  return request<T.UpdateModelConfigResult>(
    `/model-configs/${encodeURIComponent(config_id)}`,
    { ...options, method: "PATCH", body: JSON.stringify(input) },
  );
}

/** DELETE /api/v1/model-configs/{config_id} */
export function deleteModelConfig(
  config_id: string,
  options: RequestOptions = {},
): Promise<T.DeleteModelConfigResult> {
  return request<T.DeleteModelConfigResult>(
    `/model-configs/${encodeURIComponent(config_id)}`,
    { ...options, method: "DELETE" },
  );
}

/** POST /api/v1/model-configs/discover */
export function discoverModels(
  input: T.DiscoverModelsInput,
  options: RequestOptions = {},
): Promise<T.DiscoverModelsResult> {
  return request<T.DiscoverModelsResult>(`/model-configs/discover`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** POST /api/v1/model-configs/test */
export function testModelConfig(
  input: T.TestModelConfigInput,
  options: RequestOptions = {},
): Promise<T.TestModelConfigResult> {
  return request<T.TestModelConfigResult>(`/model-configs/test`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/model-assignments */
export function getModelAssignments(
  options: RequestOptions = {},
): Promise<T.GetModelAssignmentsResult> {
  return request<T.GetModelAssignmentsResult>(`/model-assignments`, {
    ...options,
    method: "GET",
  });
}

/** PUT /api/v1/model-assignments */
export function setModelAssignments(
  input: T.SetModelAssignmentsInput,
  options: RequestOptions = {},
): Promise<T.SetModelAssignmentsResult> {
  return request<T.SetModelAssignmentsResult>(`/model-assignments`, {
    ...options,
    method: "PUT",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/speech-settings */
export function getSpeechSettings(
  options: RequestOptions = {},
): Promise<T.GetSpeechSettingsResult> {
  return request<T.GetSpeechSettingsResult>(`/speech-settings`, {
    ...options,
    method: "GET",
  });
}

/** PUT /api/v1/speech-settings */
export function setSpeechSettings(
  input: T.SetSpeechSettingsInput,
  options: RequestOptions = {},
): Promise<T.SetSpeechSettingsResult> {
  return request<T.SetSpeechSettingsResult>(`/speech-settings`, {
    ...options,
    method: "PUT",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/voices */
export function listVoices(
  params: T.ListVoicesParams = {},
  options: RequestOptions = {},
): Promise<T.ListVoicesResult> {
  return request<T.ListVoicesResult>(withQuery(`/voices`, params), {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/speech/transcribe */
export function transcribeSpeech(
  input: T.TranscribeSpeechInput,
  options: RequestOptions = {},
): Promise<T.TranscribeSpeechResult> {
  const body = new FormData();
  body.set("file", input.file, input.fileName);
  for (const key of [
    "interview_id",
    "model",
    "base_url",
    "config_id",
    "api_key",
  ] as const) {
    if (input[key] !== undefined) body.set(key, input[key]);
  }
  return request<T.TranscribeSpeechResult>(`/speech/transcribe`, {
    ...options,
    method: "POST",
    body,
  });
}

/** POST /api/v1/speech/synthesize */
export function synthesizeSpeech(
  input: T.SynthesizeSpeechInput,
  options: RequestOptions = {},
): Promise<T.SynthesizeSpeechResult> {
  return requestBlob(`/speech/synthesize`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** POST /api/v1/speech/synthesize/stream */
export function streamSpeech(
  input: T.StreamSpeechInput,
  options: RequestOptions = {},
): Promise<T.StreamSpeechResult> {
  return requestResponse(`/speech/synthesize/stream`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** Starts configured browser/server playback through this module's transport. */
export function startSpeechPlayback(
  ...args: T.SpeechPlaybackArguments
): Promise<void> {
  return runSpeechPlayback(
    {
      synthesize: (input, signal) => synthesizeSpeech(input, { signal }),
      stream: (input, signal) => streamSpeech(input, { signal }),
    },
    ...args,
  );
}

export function speechPreviewSource(
  settings?: T.SpeechPlaybackSettings,
  interviewId?: string,
) {
  if (!settings) return undefined;
  return {
    key: JSON.stringify([
      settings.tts,
      settings.tts_config_id,
      settings.tts_base_url,
      settings.tts_api_key,
      settings.tts_model,
      settings.tts_voice,
      settings.tts_speed,
      settings.browser_voice,
      settings.edge_voice,
      interviewId,
    ]),
    play: (
      signal: AbortSignal,
      done: () => void,
      fail: (error: Error) => void,
    ) =>
      startSpeechPlayback(
        speechPreviewText,
        settings,
        signal,
        done,
        fail,
        undefined,
        undefined,
        undefined,
        interviewId,
      ),
  };
}
