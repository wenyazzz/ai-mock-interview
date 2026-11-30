import type { components } from "@/shared/contracts/generated/api";
type Schemas = components["schemas"];
export type ConnectionTest = Schemas["LastTestOutput"];

export type Provider = Schemas["ProviderOutput"];

export type ModelPreset = Schemas["PresetOutput"];

export type ModelCatalog = Schemas["ModelDiscoveryOutput"];

export type ModelCatalogEntry = Schemas["DiscoveredModel"];

export type AssignmentTask =
  "default" | "interviewer" | "judge" | "reporter" | "parser";

export interface ModelAssignments {
  assignments: Record<AssignmentTask, string | null>;
  resolved: Record<Exclude<AssignmentTask, "default">, Provider | null>;
}

type SpeechInteractionSettings = {
  asr_transport?: "batch" | "realtime";
  asr_realtime_model?: string;
  tts_streaming?: boolean;
  conservative_turn_end?: boolean;
  natural_interruption?: boolean;
};

export type SpeechSettings = Omit<
  Schemas["SpeechSettings"],
  keyof SpeechInteractionSettings
> &
  SpeechInteractionSettings;

export type SpeechSettingsInput = Omit<
  Schemas["SpeechSettingsInput"],
  keyof SpeechInteractionSettings
> &
  SpeechInteractionSettings;

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type ListModelPresetsResult = components["schemas"]["PresetList"];
export type ListModelConfigsResult = components["schemas"]["ProviderList"];
export type CreateModelConfigInput = {
  name: string;
  preset?:
    | "custom"
    | "lmstudio"
    | "openai"
    | "deepseek"
    | "qwen"
    | "zhipu"
    | "moonshot"
    | "ollama"
    | "mock";
  base_url: string;
  api_key?: string;
  model: string;
  context_window?: number | null;
  test_token?: string | null;
};
export type CreateModelConfigResult = components["schemas"]["ProviderOutput"];
export type UpdateModelConfigInput = {
  name?: string | null;
  preset?:
    | "custom"
    | "lmstudio"
    | "openai"
    | "deepseek"
    | "qwen"
    | "zhipu"
    | "moonshot"
    | "ollama"
    | "mock"
    | null;
  base_url?: string | null;
  api_key?: string | null;
  model?: string | null;
  context_window?: number | null;
  test_token?: string | null;
};
export type UpdateModelConfigResult = components["schemas"]["ProviderOutput"];
export type DeleteModelConfigResult = components["schemas"]["SuccessOutput"];
export type DiscoverModelsInput = {
  id?: string | null;
  preset?:
    | "custom"
    | "lmstudio"
    | "openai"
    | "deepseek"
    | "qwen"
    | "zhipu"
    | "moonshot"
    | "ollama"
    | "mock";
  base_url?: string | null;
  api_key?: string | null;
  speech_kind?: "asr" | "tts" | null;
};
export type DiscoverModelsResult =
  components["schemas"]["ModelDiscoveryOutput"];
export type TestModelConfigInput = {
  id?: string | null;
  name?: string;
  preset?:
    | "custom"
    | "lmstudio"
    | "openai"
    | "deepseek"
    | "qwen"
    | "zhipu"
    | "moonshot"
    | "ollama"
    | "mock";
  base_url?: string | null;
  api_key?: string;
  model?: string | null;
  context_window?: number | null;
};
export type TestModelConfigResult = components["schemas"]["TestOutput"];
export type GetModelAssignmentsResult = ModelAssignments;
export type SetModelAssignmentsInput = {
  assignments: Record<string, string | null>;
};
export type SetModelAssignmentsResult = ModelAssignments;
export type GetSpeechSettingsResult = SpeechSettings;
export type SetSpeechSettingsInput = {
  asr?: "browser" | "openai" | "disabled";
  tts?: "browser" | "openai" | "edge" | "disabled";
  asr_config_id?: string | null;
  tts_config_id?: string | null;
  asr_base_url?: string | null;
  tts_base_url?: string | null;
  asr_api_key_last4?: string;
  tts_api_key_last4?: string;
  asr_model?: string;
  asr_transport?: "batch" | "realtime";
  asr_realtime_model?: string;
  tts_model?: string;
  tts_voice?: string;
  browser_voice?: string;
  edge_voice?: string;
  tts_speed?: number;
  tts_streaming?: boolean;
  conservative_turn_end?: boolean;
  natural_interruption?: boolean;
  asr_api_key?: string | null;
  tts_api_key?: string | null;
};
export type SetSpeechSettingsResult = SpeechSettings;
export type ListVoicesParams = { provider?: "openai" | "edge" };
export type ListVoicesResult = components["schemas"]["VoiceList"];
export type TranscribeSpeechResult = components["schemas"]["TextOutput"];
export type SynthesizeSpeechInput = {
  text: string;
  interview_id?: string | null;
  config_id?: string | null;
  model?: string | null;
  voice?: string | null;
  base_url?: string | null;
  api_key?: string | null;
  speed?: number | null;
  provider?: "openai" | "edge" | null;
};
export type SynthesizeSpeechResult = Blob;
export type StreamSpeechInput = {
  text: string;
  interview_id?: string | null;
  config_id?: string | null;
  model?: string | null;
  voice?: string | null;
  base_url?: string | null;
  api_key?: string | null;
  speed?: number | null;
  provider?: "openai" | "edge" | null;
};
export type StreamSpeechResult = Response;

export type SpeechPlaybackSettings = SpeechSettings & {
  tts_base_url?: string | null;
  tts_api_key?: string;
  browser_voice?: string;
  tts_speed?: number;
};

export type SpeechPlaybackArguments = [
  text: string,
  settings: SpeechPlaybackSettings,
  signal: AbortSignal,
  onFinished: () => void,
  onError?: (error: Error) => void,
  isCurrent?: () => boolean,
  onStarted?: () => void,
  onBuffering?: () => void,
  interviewId?: string,
];
export type SpeechTransport = {
  synthesize: (
    input: SynthesizeSpeechInput,
    signal: AbortSignal,
  ) => Promise<Blob>;
  stream: (input: StreamSpeechInput, signal: AbortSignal) => Promise<Response>;
};

export type SetupModelFormProps = {
  initializeDefault?: boolean;
  onSaved: (provider: Provider) => void | Promise<void>;
  submitText?: string;
};

export type TranscribeSpeechInput = {
  file: Blob;
  fileName: string;
  interview_id?: string;
  model?: string;
  base_url?: string;
  config_id?: string;
  api_key?: string;
};
