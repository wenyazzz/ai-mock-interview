"use client";

import { useCallback, useEffect, useRef, useState } from "react";

type PreviewSource = {
  key: string;
  play: (
    signal: AbortSignal,
    done: () => void,
    fail: (error: Error) => void,
  ) => Promise<void>;
};

/** Owns only cancellation and UI state; the caller supplies the audio operation. */
export function useAudioPreview(source?: PreviewSource) {
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setError] = useState<unknown>();
  const controller = useRef<AbortController | null>(null);
  const stop = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    setPreviewing(false);
  }, []);
  useEffect(
    () => () => {
      controller.current?.abort();
      controller.current = null;
      setPreviewing(false);
    },
    [source?.key],
  );

  const preview = async () => {
    if (controller.current) {
      stop();
      return;
    }
    if (!source) return;
    const next = new AbortController();
    controller.current = next;
    setPreviewing(true);
    setError(null);
    const done = () => {
      if (controller.current === next) {
        controller.current = null;
        setPreviewing(false);
      }
    };
    try {
      await source.play(next.signal, done, (error) => {
        if (!next.signal.aborted) setError(error);
      });
    } catch (error) {
      if (!next.signal.aborted) setError(error);
      done();
    }
  };
  return { previewing, previewError, preview, stop };
}
