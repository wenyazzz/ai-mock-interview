"use client";
import { AnswerEdit } from "@/modules/interviews/components/AnswerEdit";
import { ControlConfirmation } from "@/modules/interviews/components/ControlConfirmation";
import "@/modules/interviews/components/room.css";
import { TaskWorkspace } from "@/modules/interviews/components/TaskWorkspace";
import { Transcript } from "@/modules/interviews/components/Transcript";
import { useRoomController } from "@/modules/interviews/hooks/useRoomController";
import {
  difficultyLabel,
  personaLabel,
  stageLabel,
  typeLabel,
} from "@/modules/interviews/utils/labels";
import {
  listModelConfigs,
  speechPreviewSource,
} from "@/modules/model_config/api";
import { getHealth } from "@/modules/platform/api";
import {
  ConfirmModal,
  ErrorMessage,
  Loading,
  Modal,
} from "@/shared/components/ui";
import { useAudioPreview } from "@/shared/hooks/useAudioPreview";
import { clock, duration } from "@/shared/utils/format";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  Check,
  Clock,
  Headphones,
  Keyboard,
  LoaderCircle,
  Mic,
  MicOff,
  PanelRight,
  Play,
  RotateCcw,
  Send,
  ShieldCheck,
  SkipForward,
  Wifi,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

export function Room({ id }: { id: string }) {
  const c = useRoomController(id);
  const {
    previewing,
    previewError,
    preview,
    stop: stopPreview,
  } = useAudioPreview(speechPreviewSource(c.speech, id));
  const [endOpen, setEndOpen] = useState(false);
  const [endBusy, setEndBusy] = useState(false);
  const [endError, setEndError] = useState<unknown>(null);
  const [transcriptChoice, setTranscriptChoice] = useState<boolean | null>(
    null,
  );
  const transcriptOpen =
    transcriptChoice ?? c.interview?.experience_mode !== "realistic";
  const setTranscriptOpen = (
    value: boolean | ((previous: boolean) => boolean),
  ) =>
    setTranscriptChoice(
      typeof value === "function" ? value(transcriptOpen) : value,
    );
  const [captions, setCaptions] = useState(true);
  const [editOpen, setEditOpen] = useState(false);
  const [clarifyOpen, setClarifyOpen] = useState(false);
  const [clarifyText, setClarifyText] = useState("");
  const [controlError, setControlError] = useState<unknown>(null);
  const [controlBusy, setControlBusy] = useState(false);
  const applyControl = async (action: () => Promise<unknown>) => {
    setControlBusy(true);
    setControlError(null);
    try {
      await action();
    } catch (failure) {
      setControlError(failure);
    } finally {
      setControlBusy(false);
    }
  };
  const [switchOpen, setSwitchOpen] = useState(false);
  const [speakerChecked, setSpeakerChecked] = useState(false);
  const [networkMs, setNetworkMs] = useState<number | null>(null);
  const [modelOpen, setModelOpen] = useState(false);
  const [modelId, setModelId] = useState("");
  const [recovering, setRecovering] = useState(false);
  const [recoverError, setRecoverError] = useState<unknown>(null);
  const { data: models } = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
    enabled: modelOpen,
  });
  const canAnswer =
    c.state.phase === "live" &&
    c.state.connection === "open" &&
    ["awaiting_answer", "answering", "recoverable_failure"].includes(
      c.state.turnState,
    ) &&
    !c.state.submitted &&
    (c.state.answerMode === "text" || (!c.playing && !c.buffering)) &&
    !["presented", "working"].includes(c.state.currentTask?.state || "");
  const canEditDraft =
    c.state.phase === "live" &&
    !!c.state.currentTurnId &&
    !c.state.submitted &&
    !c.state.pendingControl &&
    [
      "ai_speaking",
      "awaiting_answer",
      "answering",
      "thinking",
      "finalizing_answer",
      "recoverable_failure",
    ].includes(c.state.turnState) &&
    !["presented", "working"].includes(c.state.currentTask?.state || "");

  useEffect(() => {
    let cancelled = false;
    const measure = async () => {
      const measurements = [];
      for (let n = 0; n < 5; n++) {
        const start = performance.now();
        await getHealth();
        measurements.push(performance.now() - start);
      }
      measurements.sort((a, b) => a - b);
      if (!cancelled) setNetworkMs(Math.round(measurements[2]));
    };
    void measure().catch(() => {});
    const frame = requestAnimationFrame(() => {
      if (window.innerWidth < 1024) setTranscriptChoice(false);
    });
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (
        event.key !== " " ||
        ["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(
          (event.target as HTMLElement)?.tagName,
        ) ||
        endOpen ||
        switchOpen ||
        modelOpen ||
        !canAnswer ||
        c.state.answerMode !== "voice"
      )
        return;
      event.preventDefault();
      if (c.recording) void c.submitVoice();
      else void c.beginVoice();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canAnswer, c, endOpen, switchOpen, modelOpen]);

  const finish = async () => {
    setEndBusy(true);
    setEndError(null);
    try {
      await c.end();
      setEndOpen(false);
    } catch (error) {
      setEndError(error);
    } finally {
      setEndBusy(false);
    }
  };
  const recover = async () => {
    setRecovering(true);
    setRecoverError(null);
    try {
      await c.retryModel(modelId || undefined);
      setModelOpen(false);
    } catch (error) {
      setRecoverError(error);
    } finally {
      setRecovering(false);
    }
  };

  if (c.interviewError)
    return (
      <main className="launch-screen">
        <ErrorMessage error={c.interviewError} />
        <Link href="/dashboard" className="btn btn-outline">
          返回工作台
        </Link>
      </main>
    );
  if (!c.interview)
    return (
      <main className="launch-screen">
        <Loading text="正在加载面试…" />
      </main>
    );
  const interview = c.interview;
  const ended =
    c.state.phase === "ended" ||
    ["completed", "abandoned"].includes(interview.status);
  if (ended)
    return (
      <main className="room-ended">
        <div className="card card-pad center">
          <span className="ended-check">
            <Check size={30} />
          </span>
          <h1 className="mt24">
            {interview.session_kind === "focused_practice"
              ? "本次专项练习已结束"
              : "本场面试已结束"}
          </h1>
          <p className="muted mt8">
            已提交的回答已保存，报告会按实际考察内容生成。
          </p>
          <div className="row center wrap mt16">
            <span className="badge badge-outline">
              {interview.position_name}
            </span>
            <span className="badge badge-outline">
              {typeLabel(interview.type)}
            </span>
            <span className="badge badge-outline">
              {duration(c.displayElapsed || interview.elapsed_ms)}
            </span>
          </div>
          <p className="small muted mt16">
            报告范围取决于证据覆盖和深挖情况，未考察的内容会明确说明。
          </p>
          <div className="row center mt24">
            <Link className="btn btn-outline" href="/dashboard">
              返回工作台
            </Link>
            <Link
              className="btn btn-primary btn-lg"
              href={`/interviews/${id}/report`}
            >
              查看评估报告
            </Link>
          </div>
        </div>
      </main>
    );
  const preparing = c.state.phase === "lobby" || c.state.phase === "connecting";
  if (preparing)
    return (
      <div className="room-preparation">
        <header className="room-prep-top">
          <div className="brand">
            <span className="brand-mark">
              <Bot />
            </span>
            面试准备
          </div>
          <Link className="btn btn-ghost btn-sm" href="/dashboard">
            <ArrowLeft />
            返回工作台
          </Link>
        </header>
        <main className="prep">
          <div className="page-head">
            <div>
              <h1>准备好，就开始练习</h1>
              <p>先检查设备。你也可以全程使用文字作答。</p>
            </div>
          </div>
          <div className="prep-grid">
            <section className="card">
              <div className="card-head">
                <h2>设备检测</h2>
                <span className="small muted">使用当前语音设置检测</span>
              </div>
              <div className="card-body">
                <div className="room-check">
                  <Mic className="primary-icon" size={22} />
                  <div className="grow">
                    <b>麦克风</b>
                    <p className="small muted">
                      {c.micLabel || "点击检测后，请允许浏览器使用麦克风。"}
                    </p>
                    {c.micLabel && (
                      <div
                        className="level-meter"
                        role="meter"
                        aria-label="实时麦克风音量"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={Math.round(
                          Math.min(1, c.level * 8) * 100,
                        )}
                      >
                        <span
                          style={{
                            width: `${Math.min(1, c.level * 8) * 100}%`,
                          }}
                        />
                      </div>
                    )}
                  </div>
                  <button
                    className="btn btn-outline btn-sm"
                    onClick={() => void c.checkMicrophone()}
                  >
                    {c.micLabel ? "重新检测" : "检测麦克风"}
                  </button>
                </div>
                <div className="room-check">
                  <Headphones className="primary-icon" size={22} />
                  <div className="grow">
                    <b>扬声器</b>
                    <p className="small muted">
                      {c.speech?.tts === "openai"
                        ? `${c.speech.tts_model} · ${c.speech.tts_voice}`
                        : c.speech?.tts === "edge"
                          ? "微软在线神经语音，试听后确认可以听清。"
                          : c.speech?.tts === "disabled"
                            ? "已关闭播报，可以阅读问题文字。"
                            : "试听已选择的浏览器声音，确认可以听清。"}
                    </p>
                  </div>
                  <div className="col">
                    <button
                      className="btn btn-outline btn-sm"
                      disabled={!c.speech || c.speech.tts === "disabled"}
                      onClick={() => void preview()}
                    >
                      <Play />
                      {previewing ? "停止试听" : "播放试听"}
                    </button>
                    <button
                      className={`btn btn-sm ${speakerChecked ? "btn-soft" : "btn-ghost"}`}
                      onClick={() => {
                        stopPreview();
                        setSpeakerChecked(true);
                      }}
                    >
                      {speakerChecked ? (
                        <>
                          <Check />
                          已确认
                        </>
                      ) : (
                        "能听到"
                      )}
                    </button>
                  </div>
                </div>
                <div className="room-check">
                  <Wifi className="primary-icon" size={22} />
                  <div className="grow">
                    <b>服务连接</b>
                    <p className="small muted">
                      {networkMs === null
                        ? "正在检测网络…"
                        : `5 次请求中位数 ${networkMs} ms`}
                    </p>
                  </div>
                  <span
                    className={`badge ${c.state.connection === "open" ? "badge-success" : "badge-outline"}`}
                  >
                    {c.state.connection === "open" ? "已连接" : "连接中"}
                  </span>
                </div>
                <div className="room-check">
                  <ShieldCheck className="primary-icon" size={22} />
                  <div className="grow">
                    <b>语音识别</b>
                    <p className="small muted">
                      {c.speech?.asr === "openai"
                        ? "录音结束后由配置的兼容音频服务转写。"
                        : c.speech?.asr === "disabled"
                          ? "已关闭语音识别，使用文字作答。"
                          : "浏览器识别可能依赖浏览器厂商的网络服务，可随时切换文字。"}
                    </p>
                  </div>
                </div>
              </div>
              <div className="card-body">
                <ErrorMessage error={previewError} />
                <Link
                  className="link-btn small"
                  href={`/settings?tab=speech&returnTo=${encodeURIComponent(`/room/${id}`)}`}
                >
                  配置语音模型与音色
                </Link>
              </div>
            </section>
            <section className="card card-pad">
              <div className="row between">
                <span className="badge badge-outline">
                  {typeLabel(interview.type)} · {interview.duration_min} 分钟
                </span>
                <span
                  className={`badge ${interview.status === "ready" ? "badge-success" : interview.status === "failed" ? "badge-danger" : "badge-primary"}`}
                >
                  {interview.status === "ready"
                    ? "大纲已就绪"
                    : interview.status === "failed"
                      ? "准备失败"
                      : "生成考察大纲中"}
                </span>
              </div>
              <h2 className="mt16">{interview.position_name}</h2>
              <p className="muted small mt8">
                {stageLabel(interview.recruitment_stage)} ·{" "}
                {difficultyLabel(interview.difficulty)} ·{" "}
                {personaLabel(interview.persona)}
              </p>
              <div className="divider" />
              <h3>面试须知</h3>
              <ul className="room-notes mt12">
                <li>围绕岗位和你的实际经历，一次只问一个问题。</li>
                <li>按实际覆盖与深挖情况结束，时长是预算上限。</li>
                <li>开始后可以随时结束，已提交回答会保留。</li>
                <li>可在语音与文字之间切换；未提交的草稿不计入报告。</li>
                <li>AI 面试官 · 语音由 AI 合成。</li>
              </ul>
              {interview.persona === "pressure" && (
                <div className="alert alert-warning mt16">
                  <AlertTriangle />
                  <p>高压风格会频繁追问和质疑，评分标准与其他风格相同。</p>
                </div>
              )}
              <label className="check mt16">
                <input
                  type="checkbox"
                  checked={c.saveAudio}
                  onChange={(event) => c.setSaveAudio(event.target.checked)}
                />
                <span className="small">
                  保存本场录音，在报告中回放（30 天后自动删除）
                </span>
              </label>
              {c.notice && (
                <p className="small warn mt16" role="status">
                  {c.notice}
                </p>
              )}
              <ErrorMessage error={interview.error_message || c.state.error} />
              {interview.status === "failed" ||
              interview.status === "cancelled" ||
              interview.status === "expired" ? (
                <div className="row mt24">
                  <Link className="btn btn-outline" href="/settings?tab=models">
                    去模型设置
                  </Link>
                  <Link
                    className="btn btn-primary"
                    href={`/interviews/new?repeat=${encodeURIComponent(id)}&step=4`}
                  >
                    重新创建
                  </Link>
                </div>
              ) : (
                <div className="col mt24">
                  <button
                    className="btn btn-primary btn-lg"
                    disabled={
                      interview.status !== "ready" ||
                      c.state.connection !== "open" ||
                      c.starting
                    }
                    onClick={() => {
                      stopPreview();
                      void c.start(
                        interview.answer_mode === "text" ||
                          c.speech?.asr === "disabled"
                          ? "text"
                          : "voice",
                      );
                    }}
                  >
                    {c.starting && <LoaderCircle className="spin" />}
                    {interview.status === "ready"
                      ? "开始面试"
                      : "等待大纲生成…"}
                  </button>
                  <button
                    className="btn btn-outline"
                    disabled={
                      interview.status !== "ready" ||
                      c.state.connection !== "open" ||
                      c.starting
                    }
                    onClick={() => {
                      stopPreview();
                      void c.start("text");
                    }}
                  >
                    <Keyboard />
                    只用文字作答
                  </button>
                </div>
              )}
            </section>
          </div>
        </main>
      </div>
    );

  const turnStatus =
    c.state.currentTask &&
    ["presented", "working"].includes(c.state.currentTask.state)
      ? "阅读材料，说明你的分析"
      : c.state.turnState === "confirming_control"
        ? "请确认这次补充或更正"
        : c.state.turnState === "thinking"
          ? "留出时间，继续思考"
          : c.state.turnState === "clarifying"
            ? "正在澄清问题范围"
            : c.state.turnState === "finalizing_answer"
              ? "正在整理最后的回答"
              : c.state.turnState === "recoverable_failure"
                ? "回答已保留，可以重试"
                : c.buffering
                  ? "正在准备声音"
                  : c.playing
                    ? "面试官正在提问"
                    : c.recording
                      ? "正在听你回答"
                      : c.state.turnState === "judging"
                        ? "面试官在思考"
                        : c.state.turnState === "submitting"
                          ? "正在确认回答保存"
                          : c.state.turnState === "ai_speaking"
                            ? "正在准备完整问题"
                            : c.state.turnState === "waiting_model"
                              ? "等待模型恢复"
                              : "轮到你回答";
  return (
    <div className="room live-room">
      {editOpen && (
        <AnswerEdit
          interviewId={id}
          turns={c.state.transcript}
          onClose={() => setEditOpen(false)}
          onSaved={() => {
            c.sync();
            c.setNotice("回答更正已保存，后续判断将使用有效版本。");
          }}
        />
      )}
      <Modal
        open={clarifyOpen}
        title="澄清问题范围"
        onOpenChange={setClarifyOpen}
      >
        <p className="small muted mb16">
          说明你希望确认的条件或术语。这次澄清会保留当前问题。
        </p>
        <label className="label" htmlFor="clarification">
          想确认什么
        </label>
        <textarea
          id="clarification"
          className="textarea"
          rows={3}
          maxLength={500}
          value={clarifyText}
          onChange={(e) => setClarifyText(e.target.value)}
        />
        <ErrorMessage error={controlError} />
        <div className="row end mt16">
          <button
            className="btn btn-primary"
            disabled={controlBusy || !clarifyText.trim()}
            onClick={() =>
              void applyControl(async () => {
                await c.control("clarify", { content: clarifyText });
                setClarifyOpen(false);
                setClarifyText("");
              })
            }
          >
            {controlBusy ? "正在发送…" : "确认题意"}
          </button>
        </div>
      </Modal>
      <header className="room-top">
        <div className="row g12">
          <span className="ai-label">
            <Bot />
            AI 面试官 · 语音由 AI 合成
          </span>
          <span className="room-position strong">
            {interview.position_name} · {typeLabel(interview.type)}
          </span>
        </div>
        <div className="room-meta num">
          <span>
            {c.state.sessionPhase === "opening"
              ? "自我介绍"
              : c.state.sessionPhase === "candidate_qa"
                ? "反问环节"
                : `第 ${c.state.topicIndex || 1} / 约 ${c.state.topicTotal || "—"} 题`}
          </span>
          <span className="sep" />
          <span
            className="row g4"
            title={`有效交流时间；系统等待 ${clock(c.state.systemWaitMs)}`}
          >
            <Clock />
            {clock(c.displayElapsed)} / {clock(interview.duration_min * 60_000)}
          </span>
        </div>
        <div className="row">
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setTranscriptOpen((value) => !value)}
            aria-expanded={transcriptOpen}
          >
            <PanelRight />
            对话记录
          </button>
          <button
            className="btn btn-danger-outline btn-sm"
            onClick={() => setEndOpen(true)}
          >
            结束面试
          </button>
        </div>
      </header>
      {c.state.connection === "reconnecting" && (
        <div className="conn-banner" role="status">
          <Wifi />
          网络中断，正在重连并确认回答是否保存…
        </div>
      )}
      {c.notice && (
        <div className="room-notice" role="status">
          {c.notice}
          <button
            aria-label="关闭提示"
            className="btn btn-ghost btn-icon"
            onClick={() => c.setNotice(null)}
          >
            <X />
          </button>
        </div>
      )}
      <div
        className={`room-body ${!transcriptOpen ? "without-transcript" : ""}`}
      >
        <main className="room-main">
          <div className="stage">
            <div className={`speaker ${c.playing ? "talking" : ""}`}>
              <Bot size={42} />
            </div>
            <div className="speaker-state" role="status" aria-live="polite">
              {c.recording ? (
                <Mic size={14} className="bad" />
              ) : c.state.turnState === "judging" ? (
                <LoaderCircle className="spin" size={14} />
              ) : (
                <Bot size={14} />
              )}
              {turnStatus}
            </div>
            <h1 className="question" aria-live="polite">
              {captions || c.state.answerMode === "text" || !c.playing
                ? c.state.questionText || "正在准备下一条问题…"
                : "请听面试官的问题"}
            </h1>
            {c.state.clarificationText && (
              <p className="room-clarification" role="status">
                {c.state.clarificationText}
              </p>
            )}
            {c.state.systemWaitMs > 0 && (
              <span className="small muted">
                本场系统等待 {clock(c.state.systemWaitMs)}，未计入有效交流时间
              </span>
            )}
            {c.state.questionKind === "follow_up" && (
              <span className="badge badge-primary">
                结合上一条回答继续追问
              </span>
            )}
            <div className="row">
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => void c.replay()}
                disabled={!c.state.questionText}
              >
                <RotateCcw />
                重听问题
              </button>
              {interview.experience_mode === "realistic" && (
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={() => setCaptions((value) => !value)}
                  aria-pressed={captions}
                >
                  {captions ? "收起播报字幕" : "显示字幕"}
                </button>
              )}
              {(c.playing || c.buffering) && (
                <button
                  className="btn btn-soft btn-sm"
                  onClick={c.skipPlayback}
                >
                  <SkipForward />
                  跳过播报
                </button>
              )}
            </div>
          </div>
          <div className="room-controls row wrap">
            <button
              className="btn btn-outline btn-sm"
              disabled={
                controlBusy ||
                c.state.connection !== "open" ||
                !["awaiting_answer", "answering", "thinking"].includes(
                  c.state.turnState,
                )
              }
              onClick={() =>
                void applyControl(
                  c.state.turnState === "thinking" ? c.resumeThinking : c.think,
                )
              }
            >
              {c.state.turnState === "thinking" ? "继续回答" : "让我想一下"}
            </button>
            {c.state.turnState === "thinking" &&
              c.state.thinkingExtensions < 1 && (
                <button
                  className="btn btn-ghost btn-sm"
                  disabled={controlBusy}
                  onClick={() => void applyControl(c.think)}
                >
                  再想 30 秒
                </button>
              )}
            <button
              className="btn btn-outline btn-sm"
              disabled={
                controlBusy ||
                c.state.connection !== "open" ||
                !["awaiting_answer", "thinking"].includes(c.state.turnState)
              }
              onClick={() => setClarifyOpen(true)}
            >
              澄清题意
            </button>
            <button
              className="btn btn-ghost btn-sm"
              disabled={
                c.state.connection !== "open" ||
                !c.state.transcript.some(
                  (turn) =>
                    turn.role === "candidate" && turn.kind !== "no_input",
                )
              }
              onClick={() => setEditOpen(true)}
            >
              补充 / 更正回答
            </button>
          </div>
          <ErrorMessage error={controlError} />
          {c.state.pendingControl && (
            <ControlConfirmation
              key={c.state.pendingControl.id}
              interviewId={id}
              control={c.state.pendingControl}
              sourceContent={
                c.state.transcript.find(
                  (turn) => turn.id === c.state.pendingControl?.source_turn_id,
                )?.content
              }
              onResolved={c.sync}
            />
          )}
          {c.state.currentTask &&
            ["discussion", "completed"].includes(c.state.currentTask.state) && (
              <details className="task-submission-details">
                <summary>查看任务材料与已提交分析</summary>
                <TaskWorkspace
                  interviewId={id}
                  task={c.state.currentTask}
                  elapsedMs={c.displayElapsed}
                  disabled
                  onSubmitted={c.sync}
                  onWorking={() => {}}
                />
              </details>
            )}
          {c.state.turnState === "thinking" && (
            <p className="small muted room-thinking" role="status">
              静音自动提交已暂停，思考计入本题时间。
              {c.state.thinkingUntil &&
                `本次思考至 ${new Date(c.state.thinkingUntil).toLocaleTimeString("zh-CN", { timeZone: "Asia/Shanghai" })}`}
            </p>
          )}
          {c.state.currentTask &&
          ["presented", "working", "submitted"].includes(
            c.state.currentTask.state,
          ) ? (
            <TaskWorkspace
              key={`${c.state.currentTask.topic_id}:${c.state.currentTask.revision}`}
              interviewId={id}
              task={c.state.currentTask}
              elapsedMs={c.displayElapsed}
              disabled={c.state.connection !== "open"}
              onSubmitted={c.sync}
              onWorking={() => {
                c.skipPlayback();
                void applyControl(() => c.control("task_working"));
              }}
            />
          ) : c.state.pendingControl ? null : c.state.turnState ===
            "waiting_model" ? (
            <section className="waiting-model card card-pad">
              <div className="row">
                <AlertTriangle className="warn" />
                <h2>模型暂时不可用</h2>
              </div>
              <p className="muted mt8">
                已提交的回答已保存，有效计时已暂停。恢复时会继续未完成的动作。
              </p>
              <p className="small muted mt8">
                本次等待截止：
                {c.state.retryDeadline
                  ? new Date(c.state.retryDeadline).toLocaleTimeString(
                      "zh-CN",
                      { timeZone: "Asia/Shanghai" },
                    )
                  : "正在同步"}
              </p>
              <ErrorMessage error={c.state.error || recoverError} />
              <div className="row wrap mt16">
                <button
                  className="btn btn-primary"
                  disabled={recovering}
                  onClick={() => void recover()}
                >
                  {recovering && <LoaderCircle className="spin" />}重试模型
                </button>
                <button
                  className="btn btn-outline"
                  onClick={() => setModelOpen(true)}
                >
                  更换模型继续
                </button>
                <Link
                  className="btn btn-ghost"
                  href={`/settings?tab=models&returnTo=${encodeURIComponent(`/room/${id}`)}`}
                >
                  去模型设置
                </Link>
              </div>
            </section>
          ) : (
            <section className="answer-bar">
              <ErrorMessage error={c.state.error} />
              {c.state.error && c.state.turnState === "submitting" && (
                <button
                  className="btn btn-outline btn-sm mb12"
                  onClick={c.sync}
                >
                  同步作答状态
                </button>
              )}
              <div className="row between mb12">
                <span className="small muted">
                  {c.state.answerMode === "text"
                    ? "文字作答 · Ctrl / ⌘ + Enter 提交"
                    : c.speech?.asr === "openai" &&
                        c.speech.asr_transport !== "realtime"
                      ? `完整录音 · 静音 ${c.user?.settings.silence_seconds || 3} 秒提交，也可手动结束`
                      : `语音作答 · 稳定字幕与静音后判断是否回答完毕`}
                </span>
                <button
                  className="btn btn-ghost btn-sm"
                  disabled={c.state.turnState === "submitting"}
                  onClick={() => setSwitchOpen(true)}
                >
                  {c.state.answerMode === "text" ? <Mic /> : <Keyboard />}
                  {c.state.answerMode === "text" ? "改用语音" : "改用文字"}
                </button>
              </div>
              {c.state.answerMode === "text" ? (
                <>
                  <textarea
                    className="textarea room-answer-input"
                    rows={5}
                    aria-label="我的回答"
                    value={c.draft}
                    onFocus={c.startText}
                    onChange={(event) => {
                      c.startText();
                      c.updateDraft(event.target.value);
                    }}
                    placeholder={
                      c.state.turnState === "thinking"
                        ? "可以先整理文字，点击「继续回答」后提交…"
                        : canAnswer
                          ? interview.experience_mode === "realistic"
                            ? "输入你的回答…"
                            : "先说结论，再说明依据和你的实际经历…"
                          : "可以先整理文字，问题准备完成后提交…"
                    }
                    disabled={!canEditDraft}
                    onKeyDown={(event) => {
                      if (
                        event.key === "Enter" &&
                        (event.ctrlKey || event.metaKey)
                      ) {
                        event.preventDefault();
                        if (canAnswer) void c.submitText();
                      }
                    }}
                  />
                  <div className="row between mt12">
                    <span
                      className={`small ${c.draft.length > 1400 ? "warn" : "muted"}`}
                    >
                      {c.draft.length} / 1500
                    </span>
                    <button
                      className="btn btn-primary btn-lg"
                      onClick={() => void c.submitText()}
                      disabled={!canAnswer}
                    >
                      <Send />
                      {c.state.turnState === "submitting"
                        ? "正在提交…"
                        : "提交回答"}
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <div
                    className={`voice-transcript ${c.recording ? "is-recording" : ""}`}
                    role="status"
                    aria-live="polite"
                  >
                    {c.speech?.asr === "openai" &&
                    c.speech.asr_transport !== "realtime" &&
                    c.recording
                      ? "正在录音，点击「回答完毕」后转写…"
                      : c.voiceText ||
                        (c.recording
                          ? "正在听，请说出你的回答…"
                          : "点击「开始回答」后再开口。")}
                  </div>
                  <div className="row between mt12">
                    <div className="row g12">
                      {c.recording ? (
                        <>
                          <span className="rec-dot" />
                          <span className="small muted">
                            {clock(c.answerDuration)} / 04:00
                          </span>
                          <div className="level-meter compact">
                            <span
                              style={{
                                width: `${Math.min(1, c.level * 8) * 100}%`,
                              }}
                            />
                          </div>
                        </>
                      ) : (
                        <span className="small muted">
                          <MicOff size={14} /> 当前未收音
                        </span>
                      )}
                    </div>
                    <button
                      className="btn btn-primary btn-lg"
                      disabled={!canAnswer}
                      onClick={() =>
                        c.recording ? void c.submitVoice() : void c.beginVoice()
                      }
                    >
                      <Mic />
                      {c.recording ? "回答完毕" : "开始回答"}
                    </button>
                  </div>
                  {c.answerDuration > 210_000 && c.recording && (
                    <p className="small warn mt8">
                      单次回答还剩{" "}
                      {Math.max(
                        0,
                        Math.ceil((240_000 - c.answerDuration) / 1000),
                      )}{" "}
                      秒。
                    </p>
                  )}
                  {c.quietRemaining !== null && c.recording && (
                    <div className="row center silence-prompt mt8">
                      <span>
                        {Math.max(1, Math.ceil(c.quietRemaining / 1000))}{" "}
                        秒后自动提交
                      </span>
                      <button className="link-btn" onClick={c.continueSpeaking}>
                        继续说
                      </button>
                    </div>
                  )}
                </>
              )}
              {c.recoverableAudio && (
                <div className="room-recovery mt12" role="status">
                  <p>未提交录音已保留。可以重试转写，或核对已有文字后提交。</p>
                  <div className="row wrap mt8">
                    <button
                      className="btn btn-outline btn-sm"
                      disabled={
                        c.state.connection !== "open" || c.state.submitted
                      }
                      onClick={() => void c.submitVoice()}
                    >
                      重试录音转写
                    </button>
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={c.discardAudio}
                    >
                      丢弃这份录音
                    </button>
                  </div>
                </div>
              )}
              {canAnswer && c.state.sessionPhase !== "opening" && (
                <div className="room-skip">
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={() =>
                      void c.submitText(
                        c.state.sessionPhase === "candidate_qa"
                          ? "没有其他问题"
                          : "跳过",
                      )
                    }
                  >
                    {c.state.sessionPhase === "candidate_qa"
                      ? "没有问题，结束本场"
                      : "跳过这题"}
                  </button>
                </div>
              )}
            </section>
          )}
        </main>
        {transcriptOpen && (
          <Transcript
            turns={c.state.transcript}
            onClose={() => setTranscriptOpen(false)}
          />
        )}
      </div>
      <ConfirmModal
        open={endOpen}
        onOpenChange={setEndOpen}
        title="结束本场面试？"
        description="已提交的回答会保留。当前还没提交的录音和文字草稿会丢弃，报告会按实际考察证据生成。"
        confirmText="结束面试"
        onConfirm={() => void finish()}
        busy={endBusy}
        error={endError}
      />
      <Modal
        open={switchOpen}
        onOpenChange={setSwitchOpen}
        title={c.state.answerMode === "voice" ? "改用文字作答" : "改用语音作答"}
        description={
          c.state.answerMode === "voice"
            ? "停止当前录音，把已有转写带入可编辑的文字草稿。核对后再提交。"
            : "文字草稿会保留；新的语音回答不会自动合并这份草稿。"
        }
      >
        <div className="row end">
          <button
            className="btn btn-outline"
            onClick={() => setSwitchOpen(false)}
          >
            继续当前方式
          </button>
          <button
            className="btn btn-primary"
            onClick={() => {
              void c.switchMode(
                c.state.answerMode === "voice" ? "text" : "voice",
              );
              setSwitchOpen(false);
            }}
          >
            切换作答方式
          </button>
        </div>
      </Modal>
      <Modal
        open={modelOpen}
        onOpenChange={setModelOpen}
        title="选择模型恢复面试"
        description="新的配置只用于本次明确恢复的未完成动作，已提交回答会继续保留。"
      >
        <div className="field">
          <label htmlFor="recover-model" className="label">
            可用模型
          </label>
          <select
            id="recover-model"
            className="select"
            value={modelId}
            onChange={(event) => setModelId(event.target.value)}
          >
            <option value="">沿用本场模型重试</option>
            {models?.items.map((model) => (
              <option key={model.id} value={model.id}>
                {model.name} · {model.model} · v{model.version}
              </option>
            ))}
          </select>
        </div>
        <ErrorMessage error={recoverError} />
        <div className="row end">
          <button
            className="btn btn-primary"
            disabled={recovering}
            onClick={() => void recover()}
          >
            {recovering && <LoaderCircle className="spin" />}恢复面试
          </button>
        </div>
      </Modal>
    </div>
  );
}
