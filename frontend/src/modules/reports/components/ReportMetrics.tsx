"use client";

export function LatencyMetrics({
  metrics,
}: {
  metrics: Record<string, unknown>;
}) {
  type Stage = {
    stage: string;
    clock_source: string;
    response_kind: string;
    sample_count: number;
    event_count: number;
    status_counts: Record<string, number>;
    p50_ms: number | null;
    p90_ms: number | null;
  };
  const stages = Array.isArray(metrics.stages)
    ? (metrics.stages as Stage[])
    : [];
  const labels: Record<string, string> = {
    end_detection: "停说至结束确认",
    response_delay: "确认至首个有效回应",
    asr: "语音识别",
    judge: "回答判断",
    question_approval: "提问生成与批准",
    tts: "播报请求至播放",
    tts_download: "音频下载",
  };
  const kinds: Record<string, string> = {
    normal_question: "正常提问",
    clarification: "澄清",
    control_confirmation: "更正或操作确认",
    candidate_qa: "反问回复",
  };
  const display = (duration: number | null) =>
    typeof duration === "number"
      ? `${(duration / 1000).toFixed(2)} 秒`
      : "无成功样本";
  return (
    <section className="card card-pad section-space">
      <h2>本场已测路径</h2>
      <p className="hint mt8">
        浏览器与服务端分别统计；失败、取消和超时列入次数，延迟分位数仅使用成功且有完整时长的样本。没有测到的路径不推算。
      </p>
      {stages.filter((stage) => labels[stage.stage]).length ? (
        <div style={{ overflowX: "auto" }}>
          <table className="table mt16">
            <thead>
              <tr>
                <th>阶段</th>
                <th>样本</th>
                <th>P50</th>
                <th>P90</th>
                <th>失败 / 超时 / 取消</th>
              </tr>
            </thead>
            <tbody>
              {stages
                .filter((stage) => labels[stage.stage])
                .map((stage, index) => (
                  <tr key={index}>
                    <td>
                      {labels[stage.stage]}
                      <p className="hint">
                        {kinds[stage.response_kind] || "正常提问"} ·{" "}
                        {stage.clock_source === "browser" ? "浏览器" : "服务端"}
                      </p>
                    </td>
                    <td>
                      {stage.sample_count} / {stage.event_count}
                    </td>
                    <td>{display(stage.p50_ms)}</td>
                    <td>{display(stage.p90_ms)}</td>
                    <td>
                      {stage.status_counts.failure || 0} /{" "}
                      {stage.status_counts.timeout || 0} /{" "}
                      {stage.status_counts.cancelled || 0}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted mt12">这场面试尚未收到可用的时长记录。</p>
      )}
      {typeof metrics.unpaired_events === "number" &&
        metrics.unpaired_events > 0 && (
          <p className="hint mt12">
            有 {metrics.unpaired_events}{" "}
            个事件尚未形成完整区间，未跨页面或跨时钟补算。
          </p>
        )}
    </section>
  );
}

export function SpeechMetrics({
  metrics,
}: {
  metrics: Record<string, unknown>;
}) {
  const rate =
    metrics.words_per_minute ??
    metrics.characters_per_minute ??
    metrics.speech_rate;
  const filler = metrics.filler_count ?? metrics.filler_word_count;
  const average =
    metrics.average_answer_seconds ??
    (typeof metrics.average_answer_ms === "number"
      ? metrics.average_answer_ms / 1000
      : null);
  const longest = metrics.longest_answer_seconds;
  const fillers = Array.isArray(metrics.fillers)
    ? metrics.fillers.filter(
        (value): value is { word: string; quote: string } =>
          !!value &&
          typeof value === "object" &&
          "word" in value &&
          "quote" in value &&
          typeof value.word === "string" &&
          typeof value.quote === "string",
      )
    : [];
  return (
    <>
      <div className="grid3">
        <div>
          <p className="small muted">语速</p>
          <b>
            {typeof rate === "number"
              ? `${Math.round(rate)} 字 / 分钟`
              : "暂无可用数据"}
          </b>
        </div>
        <div>
          <p className="small muted">填充词</p>
          <b>{typeof filler === "number" ? `${filler} 次` : "暂无可用数据"}</b>
        </div>
        <div>
          <p className="small muted">平均作答时长</p>
          <b>
            {typeof average === "number"
              ? `${Math.round(average)} 秒`
              : "暂无可用数据"}
          </b>
        </div>
      </div>
      <p className="hint mt16">
        {typeof metrics.speed_basis_label === "string"
          ? metrics.speed_basis_label
          : "语速按可用作答总时长计算，仅作表达参考，不作为专业能力评分依据。"}
      </p>
      {typeof longest === "number" && (
        <p className="hint mt8">最长作答 {Math.round(longest)} 秒</p>
      )}
      {fillers.length > 0 && (
        <div className="mt16">
          <h3>填充词示例</h3>
          {fillers.slice(0, 3).map((item, i) => (
            <p className="small muted mt8" key={i}>
              「{item.word}」：{item.quote}
            </p>
          ))}
        </div>
      )}
      {typeof metrics.unavailable_reason === "string" && (
        <p className="hint mt8">{metrics.unavailable_reason}</p>
      )}
    </>
  );
}
