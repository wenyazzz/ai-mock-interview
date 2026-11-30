type AnalyticValue = string | number | boolean | null;
type EventName =
  | "interview_created"
  | "interview_started"
  | "answer_submitted"
  | "interview_finished"
  | "report_viewed"
  | "speech_phase"
  | "turn_control";

// Analytics stays in the deployment. An explicit local subscriber can provide its own sink.
// Never include resume content, answers, credentials or audio in event properties.
export function track(
  name: EventName,
  properties: Record<string, AnalyticValue>,
): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent("mock-interview:analytics", {
      detail: { name, properties, timestamp: new Date().toISOString() },
    }),
  );
}
