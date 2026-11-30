"use client";
import { deleteInterview, listInterviews } from "@/modules/interviews/api";
import { getTrend } from "@/modules/reports/api";
import { ScoreBadge } from "@/modules/reports/components/ScoreBadge";

import type { Interview } from "@/modules/interviews/types";
import { typeLabels } from "@/modules/interviews/types";
import { shortPosition } from "@/modules/reports/utils/format";
import {
  ConfirmModal,
  Empty,
  ErrorMessage,
  Loading,
} from "@/shared/components/ui";
import { displayDate, displayDuration } from "@/shared/utils/format";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";

const ScoresChart = dynamic(
  () =>
    import("@/modules/reports/components/Charts").then((m) => m.ScoresChart),
  { ssr: false },
);

export function HistoryPage() {
  const client = useQueryClient();
  const [type, setType] = useState("");
  const [position, setPosition] = useState("");
  const [groupKey, setGroupKey] = useState("");
  const [deleting, setDeleting] = useState<Interview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const interviews = useInfiniteQuery({
    queryKey: ["interviews", "history", type],
    queryFn: ({ pageParam }) =>
      listInterviews({
        limit: 20,
        type: type || undefined,
        cursor: pageParam || undefined,
      }),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_cursor || undefined,
  });
  const stats = useQuery({
    queryKey: ["stats-trend"],
    queryFn: () => getTrend(),
  });
  const all =
    interviews.data?.pages
      .flatMap((p) => p.items)
      .filter((i) => !!i.started_at) || [];
  const filtered = all.filter(
    (i) => !position || i.position_category === position,
  );
  const selectedGroup =
    stats.data?.groups.find((g) => g.key === groupKey) || stats.data?.groups[0];
  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setError(null);
    try {
      await deleteInterview(deleting.id);
      await client.invalidateQueries({ queryKey: ["interviews"] });
      await client.invalidateQueries({ queryKey: ["stats-trend"] });
      setDeleting(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>历史记录</h1>
          <p>回看回答和反馈，观察相同条件下的练习表现。</p>
        </div>
        <Link className="btn btn-primary" href="/interviews/new">
          新建面试
        </Link>
      </div>
      <section className="card mb16">
        <div className="card-head">
          <h2>分数趋势</h2>
          {!!stats.data?.groups.length && (
            <select
              className="select"
              style={{ maxWidth: 360 }}
              aria-label="可比条件分组"
              value={selectedGroup?.key || ""}
              onChange={(e) => setGroupKey(e.target.value)}
            >
              {stats.data.groups.map((group) => (
                <option key={group.key} value={group.key}>
                  {group.label}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="card-body">
          {selectedGroup && selectedGroup.records.length >= 2 ? (
            <>
              <p className="hint mb12">
                只比较相同求职阶段、岗位与
                JD、类型、难度、量表及评估模型版本的完整报告。
              </p>
              <ScoresChart
                data={selectedGroup.records.map((record) => ({
                  date: displayDate(record.date),
                  score: record.score,
                }))}
              />
            </>
          ) : (
            <div className="empty-state" style={{ padding: "24px 16px" }}>
              <p>可比的完整报告还不足 2 场</p>
              <span className="small">
                部分报告和简短反馈保留复盘，不参与总分趋势。
              </span>
              {selectedGroup?.records[0] && (
                <Link
                  href={`/interviews/${selectedGroup.records[0].interview_id}/report`}
                >
                  查看当前完整报告 · {selectedGroup.records[0].score} 分
                </Link>
              )}
            </div>
          )}
        </div>
      </section>
      <section className="card">
        <div className="toolbar">
          <select
            className="select"
            style={{ width: 160 }}
            aria-label="筛选方向"
            value={position}
            onChange={(e) => setPosition(e.target.value)}
          >
            <option value="">全部方向</option>
            {["前端", "后端", "Agent", "算法", "具身智能", "其他"].map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
          <select
            className="select"
            style={{ width: 150 }}
            aria-label="筛选面试类型"
            value={type}
            onChange={(e) => setType(e.target.value)}
          >
            <option value="">全部面试类型</option>
            {Object.entries(typeLabels).map(([value, label]) => (
              <option value={value} key={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <ErrorMessage
          error={interviews.error || stats.error || error}
          retry={() => interviews.refetch()}
        />
        {interviews.isPending ? (
          <Loading />
        ) : filtered.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>目标岗位</th>
                  <th>类型</th>
                  <th>日期</th>
                  <th>用时</th>
                  <th>报告</th>
                  <th className="right">操作</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((i) => (
                  <tr key={i.id}>
                    <td className="cell-title">
                      <b>{shortPosition(i.position_name)}</b>
                      {i.company && <p className="small muted">{i.company}</p>}
                      {i.status === "abandoned" && (
                        <span className="badge badge-warning">已中断</span>
                      )}
                    </td>
                    <td>{typeLabels[i.type]}</td>
                    <td>{displayDate(i.created_at, true)}</td>
                    <td>{displayDuration(i.elapsed_ms)}</td>
                    <td>
                      <ScoreBadge
                        score={i.overall_score}
                        grade={i.grade}
                        scope={i.report_scope}
                        status={i.report_status}
                      />
                    </td>
                    <td className="cell-actions">
                      <div className="actions">
                        <Link
                          className="btn btn-ghost btn-sm"
                          href={
                            i.status === "in_progress"
                              ? `/room/${i.id}`
                              : `/interviews/${i.id}/report`
                          }
                        >
                          {i.status === "in_progress" ? "继续面试" : "查看报告"}
                        </Link>
                        <button
                          className="btn btn-ghost btn-sm btn-icon bad"
                          aria-label={`删除 ${i.position_name} 面试`}
                          onClick={() => {
                            setError(null);
                            setDeleting(i);
                          }}
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            title={all.length ? "没有符合筛选的面试" : "还没有面试记录"}
            description="完成第一场练习后，在这里回看完整对话和报告。"
          >
            <Link className="btn btn-primary" href="/interviews/new">
              开始第一场面试
            </Link>
          </Empty>
        )}
        {interviews.hasNextPage && (
          <div className="card-foot">
            <button
              className="btn btn-outline"
              disabled={interviews.isFetchingNextPage}
              onClick={() => interviews.fetchNextPage()}
            >
              {interviews.isFetchingNextPage ? "正在加载…" : "加载更多"}
            </button>
          </div>
        )}
      </section>
      <ConfirmModal
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="删除这场面试？"
        description="删除后，对话、录音、报告和本场输入快照都无法恢复。"
        confirmText="删除面试"
        onConfirm={remove}
        busy={busy}
        error={error}
      />
    </div>
  );
}
