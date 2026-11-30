import { requestBlob as apiBlob } from "@/shared/request";
import {
  getSessionStatus,
  setSessionStatus,
  subscribeSession,
} from "@/shared/stores/session";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllGlobals();
  setSessionStatus("unknown");
});

describe("语音请求共用登录恢复", () => {
  it("刷新仍失败时通知全局登录状态并保留认证错误", async () => {
    setSessionStatus("authenticated");
    const changed = vi.fn();
    const unsubscribe = subscribeSession(changed);
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: { code: "TOKEN_EXPIRED", message: "请重新登录" },
            }),
            { status: 401 },
          ),
      ),
    );
    try {
      await expect(apiBlob("/speech/synthesize")).rejects.toMatchObject({
        status: 401,
        code: "TOKEN_EXPIRED",
        message: "请重新登录",
      });
      expect(getSessionStatus()).toBe("expired");
      expect(changed).toHaveBeenCalledOnce();
    } finally {
      unsubscribe();
    }
  });
  it("登录过期时刷新会话，然后取得实际音频", async () => {
    const urls: string[] = [];
    const fetcher = vi.fn(async (url: string) => {
      urls.push(url);
      if (url === "/api/v1/me") return new Response("{}", { status: 401 });
      if (url === "/api/v1/auth/refresh")
        return new Response("{}", { status: 200 });
      if (
        urls.filter((item) => item === "/api/v1/speech/synthesize").length === 1
      )
        return new Response("{}", { status: 401 });
      return new Response(
        new Blob(["generated audio"], { type: "audio/mpeg" }),
      );
    });
    vi.stubGlobal("fetch", fetcher);
    const blob = await apiBlob("/speech/synthesize", {
      method: "POST",
      body: JSON.stringify({ text: "试听声音" }),
    });
    expect(await blob.text()).toBe("generated audio");
    expect(urls).toEqual([
      "/api/v1/speech/synthesize",
      "/api/v1/me",
      "/api/v1/auth/refresh",
      "/api/v1/speech/synthesize",
    ]);
  });

  it("合成失败时保留服务端的可读错误", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: {
                code: "TTS_UNAVAILABLE",
                message: "所选服务不支持这个音色",
              },
            }),
            { status: 502 },
          ),
      ),
    );
    await expect(apiBlob("/speech/synthesize")).rejects.toMatchObject({
      code: "TTS_UNAVAILABLE",
      message: "所选服务不支持这个音色",
    });
  });
});
