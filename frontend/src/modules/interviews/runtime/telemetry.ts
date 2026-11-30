import { collectTelemetry } from "@/modules/interviews/api";

export type TelemetryStage =
  | "asr"
  | "tts"
  | "tts_download"
  | "speech_end"
  | "end_confirmed"
  | "response_started"
  | "end_detection"
  | "response_delay";
type Status = "success" | "failure" | "cancelled" | "timeout";
type Correlation = {
  response_kind?:
    | "normal_question"
    | "clarification"
    | "control_confirmation"
    | "candidate_qa";
  attempt_id?: string | null;
  question_turn_id?: string | null;
  response_turn_id?: string | null;
  generation_id?: string | null;
  playback_id?: string | null;
};
type Event = Correlation & {
  event_id: string;
  page_session_id: string;
  client_monotonic_ms: number;
  stage: TelemetryStage;
  status: Status;
  duration_ms?: number;
};

/** Bounded, content-free events. Retries preserve event IDs; the server deduplicates. */
export class SpeechTelemetry {
  private events: Event[] = [];
  private sending = false;
  private retry = 0;
  private closed = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  readonly pageSessionId = crypto.randomUUID();
  constructor(private interviewId: string) {
    try {
      const stored = JSON.parse(
        sessionStorage.getItem(this.storageKey) || "null",
      );
      if (
        stored &&
        Date.now() - stored.savedAt < 30 * 60_000 &&
        Array.isArray(stored.events)
      )
        this.events = stored.events.slice(-200);
    } catch {
      /* Measurements remain optional. */
    }
    if (this.events.length) this.schedule(500);
  }
  private get storageKey(): string {
    return `speech-telemetry:${this.interviewId}`;
  }
  private persist(): void {
    try {
      if (this.events.length)
        sessionStorage.setItem(
          this.storageKey,
          JSON.stringify({ savedAt: Date.now(), events: this.events }),
        );
      else sessionStorage.removeItem(this.storageKey);
    } catch {
      /* The bounded in-memory queue remains available. */
    }
  }
  private schedule(delay: number): void {
    if (this.timer || this.closed) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.flush();
    }, delay);
  }
  record(
    stage: TelemetryStage,
    status: Status,
    correlation: Correlation = {},
    durationMs?: number,
    at = performance.now(),
  ): void {
    const allowed: Correlation = {};
    if (correlation.response_kind)
      allowed.response_kind = correlation.response_kind;
    for (const key of [
      "attempt_id",
      "question_turn_id",
      "response_turn_id",
      "generation_id",
      "playback_id",
    ] as const)
      if (correlation[key]) allowed[key] = correlation[key];
    this.events.push({
      event_id: crypto.randomUUID(),
      page_session_id: this.pageSessionId,
      stage,
      status,
      client_monotonic_ms: Math.max(0, at),
      ...(durationMs === undefined
        ? {}
        : { duration_ms: Math.max(0, durationMs) }),
      ...allowed,
    });
    if (this.events.length > 200)
      this.events.splice(0, this.events.length - 200);
    this.persist();
    this.schedule(500);
  }
  async flush(): Promise<void> {
    if (this.sending || !this.events.length) return;
    this.sending = true;
    const batch = this.events.slice(0, 50);
    try {
      await collectTelemetry(this.interviewId, { events: batch });
      const sent = new Set(batch.map((event) => event.event_id));
      this.events = this.events.filter((event) => !sent.has(event.event_id));
      this.retry = 0;
    } catch {
      this.retry = Math.min(this.retry + 1, 6);
    } finally {
      this.sending = false;
      this.persist();
      if (this.events.length)
        this.schedule(
          this.retry ? Math.min(30_000, 1000 * 2 ** this.retry) : 0,
        );
    }
  }
  close(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.closed = true;
    this.persist();
    void this.flush();
  }
}
