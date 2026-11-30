import type { Report } from "@/modules/reports/types";

export function PracticeFeedback({
  target,
  assessments = [],
  onEvidence,
}: {
  target: Report["practice_target"];
  assessments: Report["coverage"]["practice_assessments"];
  onEvidence: (turnId: string) => void;
}) {
  const criteria = Array.isArray(target?.success_criteria)
    ? target.success_criteria.filter(
        (value): value is string => typeof value === "string" && !!value.trim(),
      )
    : [];
  const byCriterion = new Map(
    assessments.map((assessment) => [assessment.criterion, assessment]),
  );
  return (
    <section className="mt24" aria-label="本次完成标准">
      <h3>本次完成标准</h3>
      {criteria.length ? (
        <ul className="col mt12">
          {criteria.map((criterion, index) => {
            const assessment = byCriterion.get(criterion);
            const status = assessment?.status || "unknown";
            const evidenceTurnId = assessment?.turn_id;
            return (
              <li key={index}>
                <div className="row between wrap">
                  <span>{criterion}</span>
                  <span
                    className={`badge ${status === "met" ? "badge-success" : status === "not_met" ? "badge-warning" : "badge-outline"}`}
                  >
                    {status === "met"
                      ? "已达成"
                      : status === "not_met"
                        ? "仍需练习"
                        : "证据不足"}
                  </span>
                </div>
                {assessment?.quote && evidenceTurnId ? (
                  <blockquote className="evidence-quote mt8">
                    <p>{assessment.quote}</p>
                    <button
                      className="link-btn small mt8"
                      aria-label={`查看「${criterion}」对应回答`}
                      onClick={() => onEvidence(evidenceTurnId)}
                    >
                      查看对应回答
                    </button>
                  </blockquote>
                ) : (
                  <p className="hint mt8">本次没有足够的回答证据判断这一项。</p>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="hint mt8">
          这份报告没有保存逐项完成标准，可查看逐题反馈。
        </p>
      )}
    </section>
  );
}
