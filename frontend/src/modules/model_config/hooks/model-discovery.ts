"use client";
import { discoverModels } from "@/modules/model_config/api";

import type {
  ModelCatalog,
  ModelCatalogEntry,
} from "@/modules/model_config/types";
import type { components } from "@/shared/contracts/generated/api";
import { ApiError } from "@/shared/errors";
import { useCallback, useLayoutEffect, useRef, useState } from "react";

export type { ModelCatalog, ModelCatalogEntry };
export type ModelDiscoverySource = Partial<
  components["schemas"]["ModelDiscoverInput"]
>;

type DiscoveryState = {
  sourceKey: string;
  canonicalKey?: string;
  status: "idle" | "loading" | "ready" | "empty" | "error";
  catalog: ModelCatalog | null;
  error: unknown;
};

export function modelSourceKey(source: ModelDiscoverySource) {
  return JSON.stringify({
    id: source.id || null,
    preset: source.preset || null,
    base_url: source.base_url?.trim() || null,
    api_key: source.api_key || "",
    speech_kind: source.speech_kind || null,
  });
}

function idle(sourceKey: string): DiscoveryState {
  return { sourceKey, status: "idle", catalog: null, error: null };
}

function sourceInput(sourceKey: string): ModelDiscoverySource {
  const value = JSON.parse(sourceKey) as ModelDiscoverySource;
  if (!value.id) delete value.id;
  if (!value.preset) delete value.preset;
  if (!value.base_url) delete value.base_url;
  if (!value.speech_kind) delete value.speech_kind;
  return value;
}

export function useModelDiscovery(source: ModelDiscoverySource) {
  const sourceKey = modelSourceKey(source);
  const [stored, setStored] = useState<DiscoveryState>(() => idle(sourceKey));
  const generation = useRef(0);
  const currentSource = useRef(sourceKey);
  const activeRequest = useRef<AbortController | null>(null);
  const matches =
    stored.sourceKey === sourceKey || stored.canonicalKey === sourceKey;
  if (!matches) setStored(idle(sourceKey));
  const state = matches ? stored : idle(sourceKey);

  useLayoutEffect(() => {
    currentSource.current = sourceKey;
    return () => {
      generation.current += 1;
      activeRequest.current?.abort();
    };
  }, [sourceKey]);

  const discover = useCallback(async (): Promise<ModelCatalog | null> => {
    activeRequest.current?.abort();
    const request = new AbortController();
    activeRequest.current = request;
    const attempt = ++generation.current;
    setStored({ ...idle(sourceKey), status: "loading" });
    try {
      const input = sourceInput(sourceKey);
      if (!input.id && !input.base_url && !input.speech_kind)
        throw new ApiError(422, {
          code: "VALIDATION_FAILED",
          message: "请先填写模型服务地址，再获取模型列表。",
        });
      const catalog = await discoverModels(input, { signal: request.signal });
      if (
        request.signal.aborted ||
        attempt !== generation.current ||
        sourceKey !== currentSource.current
      )
        return null;
      setStored({
        sourceKey,
        canonicalKey: modelSourceKey({ ...input, base_url: catalog.base_url }),
        status: catalog.items.length ? "ready" : "empty",
        catalog,
        error: null,
      });
      return catalog;
    } catch (error) {
      if (
        request.signal.aborted ||
        attempt !== generation.current ||
        sourceKey !== currentSource.current
      )
        return null;
      setStored({ ...idle(sourceKey), status: "error", error });
      return null;
    }
  }, [sourceKey]);

  return { ...state, discover };
}
