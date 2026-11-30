export type SessionStatus =
  "unknown" | "authenticated" | "anonymous" | "expired";

let status: SessionStatus = "unknown";
const listeners = new Set<() => void>();

export const getSessionStatus = () => status;
export const getServerSessionStatus = (): SessionStatus => "unknown";

export function subscribeSession(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function setSessionStatus(next: SessionStatus) {
  if (status === next) return;
  status = next;
  for (const listener of listeners) listener();
}
