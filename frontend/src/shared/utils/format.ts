export function displayDate(value?: string | null, time = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "long",
    day: "numeric",
    ...(time ? { hour: "2-digit", minute: "2-digit", hour12: false } : {}),
    timeZone: "Asia/Shanghai",
  }).format(date);
}

export function displayDuration(ms?: number | null) {
  return ms ? `${Math.max(1, Math.round(ms / 60000))} 分钟` : "—";
}

export function duration(ms: number | null | undefined): string {
  const seconds = Math.floor(Math.max(0, ms || 0) / 1000);
  return seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分钟`;
}

export function clock(ms: number): string {
  const seconds = Math.floor(Math.max(0, ms) / 1000);
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
