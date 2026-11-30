export function shortPosition(name?: string | null) {
  return (name || "自定义岗位").replace(/工程师$/, "");
}
