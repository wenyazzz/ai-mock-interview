"use client";
import { cancelInterview, endInterview } from "@/modules/interviews/api";
import { ScoreBadge } from "@/modules/reports/components/ScoreBadge";

import { getMe } from "@/modules/accounts/api";
import { listInterviews } from "@/modules/interviews/api";
import { getModelAssignments } from "@/modules/model_config/api";
import { getTrend } from "@/modules/reports/api";

import type { Interview } from "@/modules/interviews/types";
import { typeLabels } from "@/modules/interviews/types";
import { dimensionLabels } from "@/modules/reports/types";
import { shortPosition } from "@/modules/reports/utils/format";
import { ConfirmModal, ErrorMessage, Loading } from "@/shared/components/ui";
import { displayDate, displayDuration } from "@/shared/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  CheckCircle2,
  Clock3,
  FileText,
  Sparkles,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";

const AbilityChart = dynamic(
  () =>
    import("@/modules/reports/components/Charts").then((m) => m.AbilityChart),
  { ssr: false },
);
const activeStates = ["preparing", "ready", "in_progress"];

export function DashboardPage() {
  const client = useQueryClient();
  const [ending, setEnding] = useState<Interview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const user = useQuery({ queryKey: ["me"], queryFn: () => getMe() });
  const models = useQuery({
    queryKey: ["model-assignments"],
    queryFn: () => getModelAssignments(),
  });
  const interviews = useQuery({
    queryKey: ["interviews", "dashboard"],
    queryFn: () => listInterviews({ limit: 10 }),
  });
  const stats = useQuery({
    queryKey: ["stats-trend"],
    queryFn: () => getTrend(),
  });
  const all = interviews.data?.items || [];
  const active = all.find((i) => activeStates.includes(i.status));
  const recent = all.filter((i) => !!i.started_at).slice(0, 3);
  const model = models.data?.resolved.interviewer;
  const ready =
    !!models.data &&
    ["interviewer", "judge", "reporter"].every((t) => {
      const p = models.data?.resolved[t as "interviewer"];
      return !!p && p.last_test?.ok;
    });
  const dimensions =
    stats.data?.recent_dimensions.filter(
      (d) => d.assessment_status === "assessed" && d.score !== null,
    ) || [];
  const group = stats.data?.groups[0];
  async function endActive() {
    if (!ending) return;
    setBusy(true);
    setError(null);
    try {
      await (ending.started_at
        ? endInterview(ending.id, { reason: "user_end" })
        : cancelInterview(ending.id));
      await client.invalidateQueries({ queryKey: ["interviews"] });
      setEnding(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (interviews.isPending || models.isPending) return <Loading />;
  return (
    <div className="page">
      <ErrorMessage
        error={interviews.error || models.error}
        retry={() => {
          interviews.refetch();
          models.refetch();
        }}
      />
      {active && (
        <div className="banner mb16">
          <Clock3 size={20} />
          <div className="grow">
            <b>你有一场面试还没完成</b>
            <p className="small muted">
              {active.position_name} · {typeLabels[active.type]} ·{" "}
              {active.duration_min} 分钟
              {!active.started_at && "，24 小时内未开始会自动过期"}
            </p>
          </div>
          <button
            className="btn btn-outline btn-sm"
            onClick={() => setEnding(active)}
          >
            放弃
          </button>
          <Link className="btn btn-primary btn-sm" href={`/room/${active.id}`}>
            继续
          </Link>
        </div>
      )}
      <div className="page-head">
        <div>
          <h1>
            {recent.length ? "欢迎回来" : "欢迎"}，{user.data?.nickname || "你"}
          </h1>
          <p>
            {recent.length
              ? "把每次练习中的反馈，变成下一场可以做好的事。"
              : "准备好简历和目标岗位，大约 5 分钟就能开始第一场模拟面试。"}
          </p>
        </div>
      </div>
      <div className="dashboard-grid">
        <section className="card hero card-pad">
          <div className="row between start">
            <div>
              <h2 style={{ fontSize: 20 }}>
                {ready ? "开始新面试" : "先接入你的 AI 面试官"}
              </h2>
              <p className="muted mt8">
                {ready
                  ? "根据岗位要求和你的经历提问、追问，结束后给出有依据的反馈。"
                  : "添加模型，测试连接后即可开始。支持云端 API 和本地 Ollama。"}
              </p>
            </div>
            <span className="hero-symbol">
              <Sparkles size={28} />
            </span>
          </div>
          <div className="hero-actions mt24">
            {ready ? (
              <>
                <Link className="btn btn-white btn-lg" href="/interviews/new">
                  {recent.length ? "新建面试" : "开始第一场面试"}
                  <ArrowRight size={17} />
                </Link>
                {recent[0] && (
                  <Link
                    className="btn btn-lg hero-secondary"
                    href={`/interviews/new?repeat=${recent[0].id}&step=4`}
                  >
                    按上次设置再来一场
                  </Link>
                )}
              </>
            ) : (
              <Link
                className="btn btn-white btn-lg"
                href="/settings?tab=models"
              >
                配置模型
                <ArrowRight size={17} />
              </Link>
            )}
          </div>
          <p className="small mt16" style={{ opacity: 0.85 }}>
            文字与语音作答 · 校招与实习 · 简历可选
          </p>
        </section>
        <section className="card card-pad">
          <div className="row between">
            <span className="muted">默认模型</span>
            <Link className="small" href="/settings?tab=models">
              模型设置
            </Link>
          </div>
          <div className="model-name mt8">{model?.model || "尚未配置"}</div>
          <p className="small muted mt4">
            {model?.name || "接入自己的模型 API"}
          </p>
          <div className="divider" />
          <div className="status-info">
            <CheckCircle2
              size={16}
              className={model?.last_test?.ok ? "ok" : "warn"}
            />
            <span>
              {model?.last_test
                ? `${model.last_test.ok ? "最近测试通过" : "最近测试失败"} · ${model.last_test.latency_ms} ms`
                : "添加并测试模型后才能面试"}
            </span>
          </div>
          {model?.last_test?.tested_at && (
            <p className="hint mt4">
              {displayDate(model.last_test.tested_at, true)}
            </p>
          )}
        </section>
        {dimensions.length >= 3 ? (
          <section className="card">
            <div className="card-head">
              <h2>能力概览</h2>
              <Link href="/interviews" className="small">
                查看历史
              </Link>
            </div>
            <div className="card-body">
              <p className="hint">
                {group?.label || "最近可比的完整报告"}
                {group && ` · 最近 ${Math.min(group.records.length, 3)} 场`}
              </p>
              <AbilityChart
                data={dimensions.map((d) => ({
                  label: dimensionLabels[d.key] || d.label,
                  score: d.score!,
                }))}
              />
              <div className="grid2">
                {[...dimensions]
                  .sort((a, b) => a.score! - b.score!)
                  .slice(0, 2)
                  .map((d) => (
                    <div key={d.key}>
                      <div className="row between">
                        <b>{dimensionLabels[d.key] || d.label}</b>
                        <span className="warn">{Math.round(d.score!)} 分</span>
                      </div>
                    </div>
                  ))}
              </div>
            </div>
          </section>
        ) : (
          <section className="card">
            <div className="card-head">
              <h2>3 步开始第一场面试</h2>
            </div>
            <div className="card-body col g24">
              {[
                {
                  n: 1,
                  title: "上传简历（可选）",
                  text: "让面试官围绕你的课程、项目或研究经历追问。",
                  href: "/resumes",
                  action: "上传简历",
                },
                {
                  n: 2,
                  title: "选择目标岗位",
                  text: "选择方向模板，或者粘贴一份招聘 JD。",
                  href: "/interviews/new",
                  action: "选择岗位",
                },
                {
                  n: 3,
                  title: "开始针对性练习",
                  text: "第一次可以选择 15 分钟综合面，先熟悉流程。",
                  href: "/interviews/new",
                  action: "新建面试",
                },
              ].map((item) => (
                <div className="guide-item" key={item.n}>
                  <span className="avatar">{item.n}</span>
                  <div className="grow">
                    <b>{item.title}</b>
                    <p className="small muted">{item.text}</p>
                  </div>
                  <Link className="btn btn-outline btn-sm" href={item.href}>
                    {item.action}
                  </Link>
                </div>
              ))}
            </div>
          </section>
        )}
        <section className="card">
          <div className="card-head">
            <h2>最近面试</h2>
            <Link className="small" href="/interviews">
              全部
            </Link>
          </div>
          {recent.length ? (
            recent.map((i) => (
              <Link
                className="list-row"
                key={i.id}
                href={`/interviews/${i.id}/report`}
                style={{ color: "inherit", textDecoration: "none" }}
              >
                <div className="grow">
                  <b>
                    {shortPosition(i.position_name)} · {typeLabels[i.type]}
                  </b>
                  <p className="small muted">
                    {displayDate(i.created_at)} ·{" "}
                    {displayDuration(i.elapsed_ms)}
                  </p>
                </div>
                <ScoreBadge
                  score={i.overall_score}
                  grade={i.grade}
                  scope={i.report_scope}
                  status={i.report_status}
                />
              </Link>
            ))
          ) : (
            <div className="empty-state">
              <FileText size={26} />
              <p>你的面试记录会出现在这里</p>
              <span className="small">完成一场练习后，回来查看反馈。</span>
            </div>
          )}
          <div className="card-body">
            <div className="row between small">
              <span className="muted">累计练习</span>
              <b>
                {stats.data?.practiced_minutes || 0} 分钟 ·{" "}
                {stats.data?.completed_count || 0} 场
              </b>
            </div>
          </div>
        </section>
      </div>
      <ConfirmModal
        open={!!ending}
        onOpenChange={(open) => !open && setEnding(null)}
        title={ending?.started_at ? "结束这场面试？" : "放弃未开始的面试？"}
        description={
          ending?.started_at
            ? "将按已提交内容生成反馈，尚未提交的回答不会保存。"
            : "取消后需要重新创建面试。"
        }
        confirmText={ending?.started_at ? "结束面试" : "放弃面试"}
        onConfirm={endActive}
        busy={busy}
        error={error}
      />
    </div>
  );
}
