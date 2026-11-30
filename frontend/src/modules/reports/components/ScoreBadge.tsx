export function ScoreBadge({
  score,
  grade,
  scope,
  status,
}: {
  score?: number | null;
  grade?: string | null;
  scope?: string | null;
  status?: string | null;
}) {
  if (score !== null && score !== undefined && scope === "full")
    return (
      <span
        className={`score-badge score-${score >= 85 ? "a" : score >= 70 ? "b" : score >= 60 ? "c" : "d"}`}
      >
        <b>{Math.round(score)} 分</b>
        {grade && <span>{grade}</span>}
      </span>
    );
  const text =
    status === "generating"
      ? "报告生成中"
      : status === "failed"
        ? "生成失败"
        : scope === "partial"
          ? "部分报告"
          : scope === "brief"
            ? "简短反馈"
            : "尚无报告";
  return (
    <span
      className={`badge ${status === "failed" ? "badge-danger" : status === "generating" ? "badge-primary" : "badge-outline"}`}
    >
      {text}
    </span>
  );
}
