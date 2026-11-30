export function safeReturnTo(value: string | null) {
  return value && /^\/interviews\/new(?:\?|$)/.test(value) ? value : null;
}
