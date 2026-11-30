export function supportsStreamPlayback(): boolean {
  return (
    typeof MediaSource !== "undefined" &&
    MediaSource.isTypeSupported("audio/mpeg")
  );
}

/** One approved question, one player. Aborting also cancels the reader and queued bytes. */
export async function playSpeechStream(
  load: (signal: AbortSignal) => Promise<Response>,
  parentSignal: AbortSignal,
  isCurrent: () => boolean,
  onStarted: () => void,
  onFinished: () => void,
  onBuffering: () => void,
  onError?: (error: Error) => void,
): Promise<void> {
  const signal = AbortSignal.any([parentSignal, AbortSignal.timeout(60_000)]);
  const response = await load(signal);
  signal.throwIfAborted();
  if (
    !response.body ||
    !response.headers.get("content-type")?.startsWith("audio/mpeg")
  )
    throw new Error("流式播放需要 MP3 音频");
  if (!isCurrent()) throw new DOMException("旧问题的语音已取消", "AbortError");
  const reader = response.body.getReader();
  const media = new MediaSource();
  const audio = new Audio();
  const url = URL.createObjectURL(media);
  let finished = false;
  let started = false;
  let playRequested = false;
  const finish = (notify = true) => {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
    audio.pause();
    void reader.cancel().catch(() => {});
    URL.revokeObjectURL(url);
    if (notify) onFinished();
  };
  const cancel = () => finish();
  const timer = setTimeout(() => finish(), 90_000);
  audio.onended = () => finish();
  audio.onerror = () => {
    onError?.(new Error("音频播放中断，完整问题仍可阅读"));
    finish();
  };
  audio.onplaying = () => {
    if (!isCurrent()) {
      finish();
      return;
    }
    started = true;
    onStarted();
  };
  audio.onwaiting = () => {
    if (!finished && isCurrent()) onBuffering();
  };
  signal.addEventListener("abort", cancel, { once: true });
  const waitEvent = (target: EventTarget, event: string) =>
    new Promise<void>((resolve, reject) => {
      const cleanup = () => {
        target.removeEventListener(event, done);
        target.removeEventListener("error", fail);
        signal.removeEventListener("abort", abort);
      };
      const done = () => {
        cleanup();
        resolve();
      };
      const fail = () => {
        cleanup();
        reject(new Error("浏览器无法解码这段语音"));
      };
      const abort = () => {
        cleanup();
        reject(new DOMException("语音已取消", "AbortError"));
      };
      target.addEventListener(event, done, { once: true });
      target.addEventListener("error", fail, { once: true });
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) abort();
    });
  try {
    const opened = waitEvent(media, "sourceopen");
    audio.src = url;
    await opened;
    signal.throwIfAborted();
    const buffer = media.addSourceBuffer("audio/mpeg");
    let total = 0;
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      if (!isCurrent())
        throw new DOMException("旧问题的语音已取消", "AbortError");
      total += value.byteLength;
      if (total > 8 * 1024 * 1024) throw new Error("语音超过单次大小限制");
      const updated = waitEvent(buffer, "updateend");
      buffer.appendBuffer(new Uint8Array(value).buffer);
      await updated;
      if (!playRequested && buffer.buffered.length) {
        playRequested = true;
        // Continue feeding bytes while the browser waits for enough playable data.
        void audio.play().catch(() => {
          onError?.(new Error("浏览器未能开始播放，完整问题仍可阅读"));
          finish();
        });
      }
    }
    if (!finished && media.readyState === "open") media.endOfStream();
    if (!total) throw new Error("语音服务没有返回音频");
  } catch (error) {
    finish(started);
    // Callers may retry the complete audio only if no sound has reached the user.
    throw Object.assign(
      error instanceof Error ? error : new Error("语音连接中断"),
      { playbackStarted: started },
    );
  }
}
