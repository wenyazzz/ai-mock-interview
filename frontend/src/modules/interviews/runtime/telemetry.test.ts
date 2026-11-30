// @vitest-environment jsdom
import { SpeechTelemetry } from "@/modules/interviews/runtime/telemetry";
import { request as api } from "@/shared/request";
import { afterEach, expect, it, vi } from "vitest";
vi.mock("@/shared/request", () => ({ request: vi.fn() }));
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
  sessionStorage.clear();
});

it("离线队列保留事件标识并自动重试，超过一批的事件全部落盘", async () => {
  vi.useFakeTimers();
  vi.mocked(api)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue({ accepted: 50 });
  const collector = new SpeechTelemetry("interview");
  for (let i = 0; i < 110; i++)
    collector.record("tts", "success", { attempt_id: "attempt" }, 120);
  await vi.advanceTimersByTimeAsync(500);
  expect(sessionStorage.getItem("speech-telemetry:interview")).toBeTruthy();
  const first = JSON.parse(String(vi.mocked(api).mock.calls[0][1]?.body));
  await vi.advanceTimersByTimeAsync(3000);
  expect(vi.mocked(api)).toHaveBeenCalledTimes(4);
  const retried = JSON.parse(String(vi.mocked(api).mock.calls[1][1]?.body));
  expect(
    retried.events.map((event: { event_id: string }) => event.event_id),
  ).toEqual(first.events.map((event: { event_id: string }) => event.event_id));
  expect(sessionStorage.getItem("speech-telemetry:interview")).toBeNull();
  collector.close();
});
