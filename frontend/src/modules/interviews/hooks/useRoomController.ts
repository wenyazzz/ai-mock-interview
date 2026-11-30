"use client";
import { getMe, updateMe } from "@/modules/accounts/api";
import {
  checkTurnCompletion,
  endInterview,
  getInterview,
  getInterviewSpeechSettings,
  getTranscript,
  resumeInterview,
  uploadAnswerAudio,
} from "@/modules/interviews/api";
import { track } from "@/modules/interviews/runtime/analytics";
import {
  clearAudioDraft,
  loadAudioDraft,
  saveAudioDraft,
  type AudioDraft,
} from "@/modules/interviews/runtime/drafts";
import { InterviewSocket } from "@/modules/interviews/runtime/InterviewSocket";
import { RealtimeRecognition } from "@/modules/interviews/runtime/realtime";
import { SpeechTelemetry } from "@/modules/interviews/runtime/telemetry";
import {
  initialRoomState,
  roomReducer,
} from "@/modules/interviews/state/roomReducer";
import type { AnswerMode, ServerMessage } from "@/modules/interviews/types";
import {
  startSpeechPlayback,
  transcribeSpeech,
} from "@/modules/model_config/api";
import {
  BrowserRecognition,
  Microphone,
  speechCapabilities,
} from "@/shared/audio/browser";
import { SilenceDetector, readyToFinish } from "@/shared/audio/silence";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

export function useRoomController(interviewId: string) {
  const [state, dispatch] = useReducer(roomReducer, initialRoomState);
  const stateRef = useRef(state);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);
  const [draft, setDraft] = useState("");
  const draftRef = useRef("");
  const [voiceText, setVoiceText] = useState("");
  const voiceRef = useRef("");
  const [recording, setRecording] = useState(false);
  const recordingRef = useRef(false);
  const [playing, setPlaying] = useState(false);
  const [buffering, setBuffering] = useState(false);
  const [recoverableAudio, setRecoverableAudio] = useState(false);
  const audioDraftRef = useRef<AudioDraft | null>(null);
  const voiceStable = useRef(false);
  const realtimeRef = useRef<RealtimeRecognition | null>(null);
  const realtimeFailure = useRef(false);
  const telemetryRef = useRef<SpeechTelemetry | null>(null);
  const transcriptRevision = useRef(0);
  const completionRevision = useRef(-1);
  const completionPending = useRef(false);
  const completionRef = useRef<() => Promise<void>>(async () => {});
  const lastSpeechAt = useRef(0);
  const responseAttempt = useRef<{
    attemptId: string;
    questionId: string;
    responseKind: "normal_question" | "candidate_qa";
  } | null>(null);
  const measuredResponses = useRef(new Set<string>());
  const responseSpeechEnd = useRef<number | null>(null);
  const responseConfirmedAt = useRef<number | null>(null);
  useEffect(() => {
    const telemetry = new SpeechTelemetry(interviewId);
    telemetryRef.current = telemetry;
    const flush = () => {
      void telemetry.flush();
    };
    window.addEventListener("pagehide", flush);
    const timer = setInterval(flush, 5000);
    return () => {
      clearInterval(timer);
      window.removeEventListener("pagehide", flush);
      telemetry.close();
      if (telemetryRef.current === telemetry) telemetryRef.current = null;
    };
  }, [interviewId]);
  const unresolvedCaption = useRef(false);
  const voiceChangedAt = useRef(0);
  const playbackIdRef = useRef<string | null>(null);
  const voiceAttemptRef = useRef<string | null>(null);
  const interruptReady = useRef(false);
  const interruptSince = useRef<number | null>(null);
  const interruptRef = useRef<() => void>(() => {});
  const thinkingPhrase = useRef("");
  const stoppingCapture = useRef<Promise<
    { blob: Blob; durationMs: number } | null | undefined
  > | null>(null);
  const [level, setLevel] = useState(0);
  const [quietRemaining, setQuietRemaining] = useState<number | null>(null);
  const [micLabel, setMicLabel] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [answerDuration, setAnswerDuration] = useState(0);
  const [displayElapsed, setDisplayElapsed] = useState(0);
  const [starting, setStarting] = useState(false);
  const socketRef = useRef<InterviewSocket | null>(null);
  const micRef = useRef<Microphone | null>(null);
  const recognitionRef = useRef<BrowserRecognition | null>(null);
  const cancelPlaybackRef = useRef<(() => void) | null>(null);
  const detectorRef = useRef<SilenceDetector | null>(null);
  const startedAt = useRef(0);
  const submitting = useRef(false);
  const startingAttempt = useRef<Promise<{
    attemptId: string;
    version: number;
    questionId: string;
  }> | null>(null);
  const beginVoiceRef = useRef<() => Promise<void>>(async () => {});
  const submitVoiceRef = useRef<() => Promise<void>>(async () => {});
  const playedTurn = useRef<string | null>(null);
  const {
    data: interview,
    error: interviewError,
    refetch: refetchInterview,
  } = useQuery({
    queryKey: ["interview", interviewId],
    queryFn: () => getInterview(interviewId),
    refetchInterval: (query) =>
      query.state.data?.status === "preparing" ? 2000 : false,
  });
  const { data: user } = useQuery({
    queryKey: ["me"],
    queryFn: () => getMe(),
  });
  const { data: speech } = useQuery({
    queryKey: ["interview-speech-settings", interviewId],
    queryFn: () => getInterviewSpeechSettings(interviewId),
    enabled: !!interview,
  });
  const userRef = useRef(user);
  const speechRef = useRef(speech);
  useEffect(() => {
    userRef.current = user;
    speechRef.current = speech;
  }, [user, speech]);
  const modeRef = useRef<AnswerMode>("text");
  const [audioChoice, setSaveAudio] = useState<boolean | null>(null);
  const saveAudio = audioChoice ?? user?.settings.save_audio ?? true;
  const saveAudioRef = useRef(saveAudio);
  useEffect(() => {
    saveAudioRef.current = saveAudio;
  }, [saveAudio]);

  const updateDraft = useCallback(
    (text: string) => {
      const current = stateRef.current;
      if (
        !current.currentTurnId ||
        current.submitted ||
        current.phase === "ended"
      )
        text = "";
      draftRef.current = text;
      setDraft(text);
      if (!current.currentTurnId) return;
      const key = `answer-draft:${interviewId}:${current.currentTurnId}`;
      try {
        if (text) sessionStorage.setItem(key, text);
        else sessionStorage.removeItem(key);
      } catch {
        /* Private browser storage may be unavailable. */
      }
    },
    [interviewId],
  );
  const syncDraft = useCallback(() => {
    const current = stateRef.current;
    const prefix = `answer-draft:${interviewId}`;
    const key =
      current.currentTurnId && !current.submitted && current.phase !== "ended"
        ? `${prefix}:${current.currentTurnId}`
        : null;
    let saved = "";
    try {
      for (let index = sessionStorage.length - 1; index >= 0; index--) {
        const storedKey = sessionStorage.key(index);
        if (
          storedKey &&
          storedKey !== key &&
          (storedKey === prefix || storedKey.startsWith(`${prefix}:`))
        )
          sessionStorage.removeItem(storedKey);
      }
      if (key) saved = sessionStorage.getItem(key) || "";
    } catch {
      saved = "";
    }
    draftRef.current = saved;
    setDraft(saved);
  }, [interviewId]);
  useEffect(() => {
    let active = true;
    void loadAudioDraft(interviewId)
      .then((saved) => {
        if (!active || !saved) return;
        audioDraftRef.current = saved;
        setRecoverableAudio(true);
        setNotice("找到未提交的录音，连接恢复后可以重试转写或使用已有文字。");
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [interviewId]);

  const control = useCallback(
    async (action: string, extra: Record<string, unknown> = {}) => {
      const current = stateRef.current;
      if (!socketRef.current || current.connection !== "open")
        throw new Error("请先恢复面试连接");
      const result = await socketRef.current.request(
        "interview.control",
        {
          action,
          question_turn_id: current.currentTurnId,
          session_version: current.sessionVersion,
          attempt_id: current.attemptId,
          ...extra,
        },
        "control.updated",
      );
      track("turn_control", { interview_id: interviewId, action });
      return result;
    },
    [interviewId],
  );
  const mediaControl = useCallback(
    (action: string, questionId: string | null, playbackId: string | null) => {
      if (!questionId) return;
      socketRef.current?.send("interview.control", {
        action,
        question_turn_id: questionId,
        playback_id: playbackId,
        session_version: stateRef.current.sessionVersion,
      });
    },
    [],
  );
  const stopPlayback = useCallback(() => {
    cancelPlaybackRef.current?.();
    cancelPlaybackRef.current = null;
    interruptReady.current = false;
    interruptSince.current = null;
    setPlaying(false);
    setBuffering(false);
  }, []);
  const stopCapture = useCallback(
    async (discard = false, finalizeRealtime = false) => {
      if (stoppingCapture.current) return stoppingCapture.current;
      const questionId = stateRef.current.currentTurnId;
      const attemptId = stateRef.current.attemptId;
      const work = async () => {
        recordingRef.current = false;
        setRecording(false);
        setQuietRemaining(null);
        const transcript = await recognitionRef.current?.stop();
        if (transcript !== undefined) {
          const latestText = recognitionRef.current?.draftText || transcript;
          unresolvedCaption.current = latestText !== transcript;
          const preserved = unresolvedCaption.current ? latestText : transcript;
          const answer =
            thinkingPhrase.current &&
            preserved.startsWith(thinkingPhrase.current)
              ? preserved.slice(thinkingPhrase.current.length).trim()
              : preserved;
          voiceRef.current = answer;
          setVoiceText(answer);
        }
        recognitionRef.current?.abort();
        recognitionRef.current = null;
        const audio = discard
          ? (await micRef.current?.discardRecording(), null)
          : await micRef.current?.stopRecording();
        if (audio?.blob.size && !discard && questionId && attemptId) {
          const saved = {
            ...audio,
            interviewId,
            questionId,
            attemptId,
            savedAt: Date.now(),
          };
          audioDraftRef.current = saved;
          setRecoverableAudio(true);
          await saveAudioDraft(saved).catch(() => {});
        }
        const realtime = realtimeRef.current;
        realtimeRef.current = null;
        if (realtime) {
          micRef.current?.attachPcm(null);
          if (finalizeRealtime && !discard) {
            const began = performance.now();
            try {
              const finalText = await realtime.stop();
              voiceRef.current = finalText;
              setVoiceText(finalText);
              voiceStable.current = true;
              realtimeFailure.current = false;
              telemetryRef.current?.record(
                "asr",
                "success",
                { attempt_id: attemptId, question_turn_id: questionId },
                performance.now() - began,
              );
            } catch (error) {
              realtimeFailure.current = true;
              telemetryRef.current?.record(
                "asr",
                "failure",
                { attempt_id: attemptId, question_turn_id: questionId },
                performance.now() - began,
              );
              throw error;
            }
          } else realtime.abort();
        }
        return audio;
      };
      const pending = work().finally(() => {
        stoppingCapture.current = null;
      });
      stoppingCapture.current = pending;
      return pending;
    },
    [interviewId],
  );

  const refreshTranscript = useCallback(async () => {
    try {
      const result = await getTranscript(interviewId);
      for (const turn of result.items) dispatch({ type: "transcript", turn });
    } catch {
      /* Snapshot remains authoritative if the network is unavailable. */
    }
  }, [interviewId]);

  const interviewStatus = interview?.status;
  useEffect(() => {
    if (interviewStatus !== "ready" && interviewStatus !== "in_progress")
      return;
    const socket = new InterviewSocket(
      interviewId,
      (message: ServerMessage) => {
        const previousTurn = stateRef.current.currentTurnId;
        const previousClarification = stateRef.current.clarificationText;
        stateRef.current = roomReducer(stateRef.current, {
          type: "server",
          message,
        });
        if (previousTurn && previousTurn !== stateRef.current.currentTurnId)
          stopPlayback();
        if (
          previousTurn !== stateRef.current.currentTurnId ||
          stateRef.current.submitted ||
          stateRef.current.phase === "ended"
        ) {
          syncDraft();
          voiceRef.current = "";
          setVoiceText("");
        }
        dispatch({ type: "server", message });
        const responseKind = stateRef.current.pendingControl
          ? "control_confirmation"
          : stateRef.current.clarificationText &&
              previousClarification !== stateRef.current.clarificationText
            ? "clarification"
            : null;
        const responseKey =
          stateRef.current.pendingControl?.id ||
          (responseKind === "clarification"
            ? `clarify:${stateRef.current.sessionVersion}`
            : null);
        if (
          responseKind &&
          responseKey &&
          responseAttempt.current &&
          !measuredResponses.current.has(responseKey)
        ) {
          measuredResponses.current.add(responseKey);
          const correlation = {
            response_kind: responseKind,
            attempt_id: responseAttempt.current.attemptId,
            question_turn_id: responseAttempt.current.questionId,
          } as const;
          if (responseSpeechEnd.current !== null)
            telemetryRef.current?.record(
              "speech_end",
              "success",
              correlation,
              undefined,
              responseSpeechEnd.current,
            );
          if (responseConfirmedAt.current !== null)
            telemetryRef.current?.record(
              "end_confirmed",
              "success",
              correlation,
              undefined,
              responseConfirmedAt.current,
            );
          telemetryRef.current?.record(
            "response_started",
            "success",
            correlation,
          );
        }
        if (
          message.type === "question.done" &&
          modeRef.current === "text" &&
          responseAttempt.current &&
          !measuredResponses.current.has(String(message.data.turn_id))
        ) {
          measuredResponses.current.add(String(message.data.turn_id));
          telemetryRef.current?.record("response_started", "success", {
            attempt_id: responseAttempt.current.attemptId,
            question_turn_id: responseAttempt.current.questionId,
            response_turn_id: String(message.data.turn_id),
            generation_id: String(
              message.data.generation_id || message.data.turn_id,
            ),
            response_kind: responseAttempt.current.responseKind,
          });
        }
        if (
          message.type === "answer.accepted" &&
          stateRef.current.submitted &&
          message.data.attempt_id === stateRef.current.attemptId &&
          message.data.question_turn_id === stateRef.current.currentTurnId
        ) {
          audioDraftRef.current = null;
          setRecoverableAudio(false);
          void clearAudioDraft(interviewId).catch(() => {});
          void refreshTranscript();
        }
        if (
          message.type === "provider.waiting" ||
          message.type === "session.completed"
        ) {
          stopPlayback();
          void stopCapture(message.type === "session.completed");
          if (message.type === "session.completed") {
            audioDraftRef.current = null;
            setRecoverableAudio(false);
            void clearAudioDraft(interviewId).catch(() => {});
          }
        }
        if (message.type === "answer.capture_closed" && recordingRef.current)
          void submitVoiceRef.current();
        if (message.type === "time.warning")
          setNotice(
            String(message.data.message || "临近时间边界，请完成并提交回答"),
          );
        if (
          message.type === "error" &&
          message.data.code === "ANSWER_TIMEOUT"
        ) {
          void stopCapture();
          setNotice("回答已到时间，已采集内容已保留，请确认是否需要重试提交。");
        }
        if (
          message.type === "session.snapshot" &&
          message.data.attempt_status === "invalidated"
        )
          setNotice(
            "已同步服务端，上一份未提交回答已失效。可以核对草稿后重新提交。",
          );
      },
      (status, message) => {
        dispatch({ type: "connection", status });
        if (status === "reconnecting") {
          stopPlayback();
          void stopCapture();
          if (voiceRef.current) updateDraft(voiceRef.current);
        }
        if (message && status === "closed")
          dispatch({ type: "error", message });
      },
    );
    socketRef.current = socket;
    void socket.connect();
    return () => {
      socket.close();
      if (socketRef.current === socket) socketRef.current = null;
    };
  }, [
    interviewStatus,
    interviewId,
    refreshTranscript,
    stopCapture,
    stopPlayback,
    syncDraft,
    updateDraft,
  ]);

  const initialMode = interview?.answer_mode;
  useEffect(() => {
    if (!initialMode) return;
    modeRef.current = initialMode;
    // Model data arrives asynchronously; publish its initial preference on the next frame.
    const frame = requestAnimationFrame(() =>
      dispatch({ type: "answer_mode", mode: initialMode }),
    );
    return () => cancelAnimationFrame(frame);
  }, [initialMode, interviewId]);

  const checkMicrophone = useCallback(async () => {
    try {
      if (!micRef.current) micRef.current = new Microphone();
      const label = await micRef.current.prepare(
        (rms) => {
          setLevel(rms);
          if (
            interruptReady.current &&
            !recordingRef.current &&
            micRef.current?.canInterrupt
          ) {
            const threshold = Math.max(
              0.045,
              (micRef.current.noiseFloor || 0.02) * 2,
            );
            if (rms > threshold) {
              interruptSince.current ??= performance.now();
              if (performance.now() - interruptSince.current >= 240) {
                interruptReady.current = false;
                micRef.current.startRecording();
                interruptRef.current();
              }
            } else interruptSince.current = null;
          }
          if (!recordingRef.current || !detectorRef.current) return;
          if (
            stateRef.current.turnState === "thinking" ||
            ["presented", "working"].includes(
              stateRef.current.currentTask?.state || "",
            )
          )
            return;
          if (rms >= (micRef.current?.noiseFloor || 0.02))
            lastSpeechAt.current = performance.now();
          const elapsed = Math.max(
            performance.now() - startedAt.current,
            micRef.current?.recordingElapsedMs || 0,
          );
          setAnswerDuration(elapsed);
          const silence = detectorRef.current.update(rms, performance.now());
          setQuietRemaining(
            silence.hasSpoken && silence.remainingMs < 2000
              ? silence.remainingMs
              : null,
          );
          if (elapsed >= 240_000) void submitVoiceRef.current();
          else if (silence.shouldSubmit) {
            if (
              speechRef.current?.asr === "openai" &&
              speechRef.current.asr_transport !== "realtime"
            )
              void submitVoiceRef.current();
            else if (
              voiceRef.current.trim() &&
              voiceStable.current &&
              performance.now() - voiceChangedAt.current >= 1600
            )
              void completionRef.current();
          }
        },
        () => {
          void stopCapture();
          setNotice("麦克风已断开，已有转写已保留，请重新检测或改用文字作答");
        },
      );
      setMicLabel(label);
      setNotice(null);
      return true;
    } catch (error) {
      setNotice(
        error instanceof Error
          ? error.message
          : "麦克风权限被拒绝，请改用文字作答",
      );
      return false;
    }
  }, [stopCapture]);

  const startAttempt = useCallback(async (mode: AnswerMode) => {
    const current = stateRef.current;
    if (
      current.phase !== "live" ||
      !current.currentTurnId ||
      current.connection !== "open" ||
      current.submitted ||
      ![
        "awaiting_answer",
        "answering",
        "finalizing_answer",
        "recoverable_failure",
      ].includes(current.turnState)
    )
      throw new Error("请等待面试官提问完成，或先恢复网络连接");
    if (
      ["active", "finalizing", "recoverable_failure"].includes(
        current.attemptStatus || "",
      ) &&
      current.attemptId
    )
      return {
        attemptId: current.attemptId,
        version: current.sessionVersion,
        questionId: current.currentTurnId,
      };
    if (startingAttempt.current) return startingAttempt.current;
    const attemptId = crypto.randomUUID();
    const questionId = current.currentTurnId;
    const pending = socketRef
      .current!.request(
        "answer.start",
        {
          question_turn_id: questionId,
          attempt_id: attemptId,
          session_version: current.sessionVersion,
          mode,
        },
        "answer.started",
      )
      .then((ack) => ({
        attemptId,
        version: Number(ack.session_version),
        questionId,
      }))
      .finally(() => {
        startingAttempt.current = null;
      });
    startingAttempt.current = pending;
    return pending;
  }, []);

  const startText = useCallback(() => {
    if (
      stateRef.current.turnState !== "awaiting_answer" ||
      stateRef.current.submitted ||
      stateRef.current.connection !== "open"
    )
      return;
    void startAttempt("text").catch((error) =>
      dispatch({
        type: "error",
        message: error instanceof Error ? error.message : "未能开始作答",
      }),
    );
  }, [startAttempt]);

  const commitAnswer = useCallback(
    async (
      text: string,
      mode: AnswerMode,
      audio?: { blob: Blob; durationMs: number } | null,
    ) => {
      if (!text.trim()) throw new Error("请先输入或说出你的回答");
      if (text.length > 1500) throw new Error("回答最多 1500 字，请精简后提交");
      const attempt = await startAttempt(mode);
      responseAttempt.current = {
        attemptId: attempt.attemptId,
        questionId: attempt.questionId,
        responseKind:
          stateRef.current.sessionPhase === "candidate_qa"
            ? "candidate_qa"
            : "normal_question",
      };
      if (mode === "text") responseConfirmedAt.current = performance.now();
      responseSpeechEnd.current =
        mode === "voice" ? lastSpeechAt.current || null : null;
      if (mode === "text")
        telemetryRef.current?.record("end_confirmed", "success", {
          attempt_id: attempt.attemptId,
          question_turn_id: attempt.questionId,
          response_kind: responseAttempt.current.responseKind,
        });
      dispatch({ type: "submitting" });
      const ack = await socketRef.current!.request(
        "answer.text",
        {
          question_turn_id: attempt.questionId,
          attempt_id: attempt.attemptId,
          session_version: attempt.version,
          text: text.trim(),
          source:
            mode === "text"
              ? "typed"
              : speechRef.current?.asr === "openai"
                ? "server_asr"
                : "browser_asr",
          duration_ms:
            audio?.durationMs ||
            Math.round(performance.now() - startedAt.current),
        },
        "answer.accepted",
        20_000,
      );
      track("answer_submitted", {
        interview_id: interviewId,
        mode,
        characters: text.length,
        duration_ms: audio?.durationMs || 0,
      });
      if (
        audio?.blob.size &&
        saveAudioRef.current &&
        typeof ack.candidate_turn_id === "string"
      ) {
        void uploadAnswerAudio(interviewId, ack.candidate_turn_id, audio.blob, {
          headers: { "Content-Type": audio.blob.type },
        })
          .then(refreshTranscript)
          .catch(() =>
            setNotice("回答已保存，录音上传未完成。文字复盘仍然可用。"),
          );
      }
      setVoiceText("");
      voiceRef.current = "";
      setQuietRemaining(null);
    },
    [interviewId, refreshTranscript, startAttempt],
  );

  const submitText = useCallback(
    async (override?: string) => {
      if (submitting.current) return;
      const text = override || draftRef.current;
      if (
        /^(让我|我再|我先)?(想一下|想一想|思考一下|等一下)[。.!！]?$/.test(
          text.trim(),
        )
      ) {
        await control("thinking")
          .then(() => updateDraft(""))
          .catch((error) =>
            dispatch({
              type: "error",
              message:
                error instanceof Error ? error.message : "思考请求未完成",
            }),
          );
        return;
      }
      if (!text.trim() || text.length > 1500) {
        dispatch({
          type: "error",
          message: !text.trim() ? "请先输入你的回答" : "回答最多 1500 字",
        });
        return;
      }
      submitting.current = true;
      try {
        await commitAnswer(text, "text");
      } catch (error) {
        dispatch({
          type: "error",
          message:
            error instanceof Error
              ? error.message
              : "提交未完成，请核对连接状态",
        });
      } finally {
        submitting.current = false;
      }
    },
    [commitAnswer, control, updateDraft],
  );

  const beginVoice = useCallback(async () => {
    if (
      recordingRef.current ||
      submitting.current ||
      document.hidden ||
      audioDraftRef.current !== null ||
      stateRef.current.finishAfterReply ||
      stateRef.current.turnState === "thinking" ||
      ["presented", "working"].includes(
        stateRef.current.currentTask?.state || "",
      ) ||
      modeRef.current !== "voice"
    )
      return;
    if (speechRef.current?.asr === "disabled") {
      setNotice("语音识别已关闭，请使用文字作答");
      return;
    }
    if (
      speechRef.current?.asr !== "openai" &&
      !speechCapabilities().recognition
    ) {
      setNotice(
        "当前浏览器不支持语音识别，请改用文字作答，或在设置中选择兼容的识别服务",
      );
      return;
    }
    try {
      if (!(await checkMicrophone())) return;
      const attempt = await startAttempt("voice");
      if (
        stateRef.current.turnState === "waiting_model" ||
        stateRef.current.phase === "ended"
      )
        return;
      voiceRef.current = "";
      setVoiceText("");
      if (voiceAttemptRef.current !== attempt.attemptId) {
        voiceAttemptRef.current = attempt.attemptId;
        startedAt.current = performance.now();
        setAnswerDuration(0);
      }
      voiceStable.current = false;
      realtimeFailure.current = false;
      completionRevision.current = -1;
      transcriptRevision.current = 0;
      lastSpeechAt.current = 0;
      unresolvedCaption.current = false;
      thinkingPhrase.current = "";
      voiceChangedAt.current = performance.now();
      detectorRef.current = new SilenceDetector(
        (userRef.current?.settings.silence_seconds || 3) * 1000,
        micRef.current?.noiseFloor || 0.02,
      );
      if (
        speechRef.current?.asr === "openai" &&
        speechRef.current.asr_transport === "realtime"
      ) {
        if (!(await micRef.current?.enablePreRoll(false, 24000)))
          throw new Error(
            "此浏览器无法采集实时音频，可使用文字或在新会话选择整段识别",
          );
      }
      recordingRef.current = true;
      setRecording(true);
      setNotice(null);
      if (saveAudioRef.current || speechRef.current?.asr === "openai")
        micRef.current?.startRecording();
      if (
        speechRef.current?.asr === "openai" &&
        speechRef.current.asr_transport === "realtime"
      ) {
        const realtime = new RealtimeRecognition();
        realtimeRef.current = realtime;
        await realtime.start(
          interviewId,
          attempt,
          (text, stable) => {
            if (
              !recordingRef.current ||
              stateRef.current.attemptId !== attempt.attemptId
            )
              return;
            if (voiceRef.current !== text) {
              transcriptRevision.current++;
              voiceChangedAt.current = performance.now();
            }
            voiceRef.current = text;
            voiceStable.current = stable;
            setVoiceText(text);
          },
          (message) => {
            realtimeFailure.current = true;
            telemetryRef.current?.record("asr", "failure", {
              attempt_id: attempt.attemptId,
              question_turn_id: attempt.questionId,
            });
            void stopCapture();
            setNotice(message);
            updateDraft(voiceRef.current);
          },
        );
        micRef.current?.attachPcm((frame) => {
          try {
            realtime.append(frame);
          } catch {
            realtimeFailure.current = true;
            void stopCapture();
            setNotice("实时识别网络积压，已有录音和字幕已保留");
          }
        });
      } else if (speechRef.current?.asr !== "openai") {
        const recognition = new BrowserRecognition();
        recognitionRef.current = recognition;
        recognition.start(
          (text, stable) => {
            if (voiceRef.current !== text) transcriptRevision.current++;
            voiceChangedAt.current = performance.now();
            voiceStable.current = stable;
            const answer =
              thinkingPhrase.current && text.startsWith(thinkingPhrase.current)
                ? text.slice(thinkingPhrase.current.length).trim()
                : text;
            voiceRef.current = answer;
            setVoiceText(answer);
            if (
              stable &&
              /^(让我|我再|我先)?(想一下|想一想|思考一下|等一下)[。.!！]?$/.test(
                text.trim(),
              )
            ) {
              if (thinkingPhrase.current === text) return;
              thinkingPhrase.current = text;
              voiceRef.current = "";
              setVoiceText("");
              detectorRef.current?.reset();
              void control("thinking").catch(() => {});
            }
          },
          (message) => {
            void stopCapture();
            setNotice(message);
            updateDraft(voiceRef.current);
          },
        );
      }
    } catch (error) {
      recordingRef.current = false;
      setRecording(false);
      await stopCapture();
      dispatch({
        type: "error",
        message: error instanceof Error ? error.message : "未能开始录音",
      });
    }
  }, [
    checkMicrophone,
    control,
    interviewId,
    startAttempt,
    stopCapture,
    updateDraft,
  ]);
  useEffect(() => {
    beginVoiceRef.current = beginVoice;
    interruptRef.current = () => {
      stopPlayback();
      mediaControl(
        "playback_skipped",
        stateRef.current.currentTurnId,
        playbackIdRef.current,
      );
      void beginVoice();
    };
  }, [beginVoice, mediaControl, stopPlayback]);

  const submitVoice = useCallback(async () => {
    if (
      submitting.current ||
      (!recordingRef.current &&
        !voiceRef.current.trim() &&
        !audioDraftRef.current)
    )
      return;
    submitting.current = true;
    const submittedQuestion = stateRef.current.currentTurnId;
    const submittedAttempt = stateRef.current.attemptId;
    const submittedKind =
      stateRef.current.sessionPhase === "candidate_qa"
        ? ("candidate_qa" as const)
        : ("normal_question" as const);
    let asrPhaseStarted: number | null = null;
    try {
      if (stateRef.current.connection !== "open")
        throw new Error("录音已保留，请在连接恢复后重试");
      const finalizing = realtimeRef.current !== null;
      if (stateRef.current.turnState === "recoverable_failure")
        await control("retry_answer");
      if (stateRef.current.turnState !== "finalizing_answer")
        await control("capture_closed");
      const speechEnded = lastSpeechAt.current;
      responseConfirmedAt.current = performance.now();
      if (speechEnded)
        telemetryRef.current?.record(
          "speech_end",
          "success",
          {
            attempt_id: submittedAttempt,
            question_turn_id: submittedQuestion,
            response_kind: submittedKind,
          },
          undefined,
          speechEnded,
        );
      telemetryRef.current?.record("end_confirmed", "success", {
        attempt_id: submittedAttempt,
        question_turn_id: submittedQuestion,
        response_kind: submittedKind,
      });
      const audio =
        (await stopCapture(false, finalizing)) || audioDraftRef.current;
      if (
        audioDraftRef.current &&
        audioDraftRef.current.questionId !== submittedQuestion
      )
        throw new Error(
          "保留的录音属于前一题，请通过回答补充入口确认目标后提交文字",
        );
      if (stateRef.current.connection !== "open")
        throw new Error("录音已保留，请在连接恢复后重试");
      if (
        stateRef.current.phase !== "live" ||
        stateRef.current.connection !== "open" ||
        stateRef.current.currentTurnId !== submittedQuestion ||
        stateRef.current.attemptId !== submittedAttempt
      )
        return;
      let text = voiceRef.current;
      if (speechRef.current?.asr !== "openai" && unresolvedCaption.current)
        throw new Error(
          "最后一句仍是临时字幕，已保留到文字草稿，请核对后用文字提交",
        );
      if (
        speechRef.current?.asr === "openai" &&
        (!finalizing || realtimeFailure.current)
      ) {
        if (!audio?.blob.size)
          throw new Error("没有采集到录音，请重新回答或使用文字作答");
        setNotice("正在转写录音，转写完成后提交…");
        const transcriptionInput = {
          file: audio.blob,
          fileName: audio.blob.type.includes("wav")
            ? "answer.wav"
            : audio.blob.type.includes("mp4")
              ? "answer.m4a"
              : "answer.webm",
          interview_id: interviewId,
        };
        const asrStartedAt = performance.now();
        asrPhaseStarted = asrStartedAt;
        text = (
          await transcribeSpeech(transcriptionInput, {
            signal: AbortSignal.timeout(18_000),
          })
        ).text;
        telemetryRef.current?.record(
          "asr",
          "success",
          { attempt_id: submittedAttempt, question_turn_id: submittedQuestion },
          performance.now() - asrStartedAt,
        );
        asrPhaseStarted = null;
        track("speech_phase", {
          interview_id: interviewId,
          phase: "asr_finalize",
          duration_ms: Math.round(performance.now() - asrStartedAt),
        });
        if (
          stateRef.current.phase !== "live" ||
          stateRef.current.connection !== "open" ||
          stateRef.current.currentTurnId !== submittedQuestion ||
          stateRef.current.attemptId !== submittedAttempt
        )
          return;
        voiceRef.current = text;
        setVoiceText(text);
        setNotice(null);
      }
      await commitAnswer(text, "voice", audio);
    } catch (error) {
      if (asrPhaseStarted !== null)
        telemetryRef.current?.record(
          "asr",
          error instanceof DOMException && error.name === "TimeoutError"
            ? "timeout"
            : "failure",
          { attempt_id: submittedAttempt, question_turn_id: submittedQuestion },
          performance.now() - asrPhaseStarted,
        );
      updateDraft(voiceRef.current);
      dispatch({
        type: "error",
        message:
          error instanceof Error
            ? error.message
            : "转写或提交未完成，可以改用文字作答",
      });
    } finally {
      submitting.current = false;
    }
  }, [commitAnswer, control, interviewId, stopCapture, updateDraft]);
  useEffect(() => {
    submitVoiceRef.current = submitVoice;
  }, [submitVoice]);

  useEffect(() => {
    completionRef.current = async () => {
      const current = stateRef.current;
      const revision = transcriptRevision.current;
      if (
        completionPending.current ||
        completionRevision.current === revision ||
        !recordingRef.current ||
        !voiceStable.current ||
        !current.attemptId ||
        !current.currentTurnId
      )
        return;
      completionPending.current = true;
      completionRevision.current = revision;
      const text = voiceRef.current;
      const lastSpeech = lastSpeechAt.current;
      try {
        if (current.dialogueVersion !== "semantic_v1") {
          if (
            readyToFinish(
              text,
              voiceStable.current,
              performance.now() - voiceChangedAt.current,
              speechRef.current?.conservative_turn_end !== false,
            )
          )
            await submitVoiceRef.current();
          return;
        }
        const result = await checkTurnCompletion(interviewId, {
          question_turn_id: current.currentTurnId,
          attempt_id: current.attemptId,
          session_version: current.sessionVersion,
          transcript: text,
          transcript_revision: revision,
        });
        if (
          !recordingRef.current ||
          current.attemptId !== stateRef.current.attemptId ||
          result.transcript_revision !== transcriptRevision.current ||
          voiceRef.current !== text ||
          lastSpeechAt.current > lastSpeech
        )
          return;
        if (result.decision === "complete") await submitVoiceRef.current();
        else if (result.decision === "thinking") {
          await control("thinking");
          setQuietRemaining(null);
        } else {
          detectorRef.current?.reset();
          setQuietRemaining(null);
          setNotice("我会等你继续，可以点击「回答完毕」结束本题。");
        }
      } catch {
        detectorRef.current?.reset();
        setQuietRemaining(null);
      } finally {
        completionPending.current = false;
      }
    };
  }, [control, interviewId]);

  const playback = useCallback(
    async (text: string, turnId?: string) => {
      stopPlayback();
      setBuffering(true);
      const controller = new AbortController();
      const questionId = turnId || stateRef.current.currentTurnId;
      const playbackId = crypto.randomUUID();
      playbackIdRef.current = playbackId;
      const requestedAt = performance.now();
      let playbackStartedAt = 0;
      let playbackFailed = false;
      let playbackFinished = false;
      const correlation = {
        attempt_id: responseAttempt.current?.attemptId,
        question_turn_id: responseAttempt.current?.questionId,
        response_turn_id: questionId,
        generation_id: questionId,
        playback_id: playbackId,
        response_kind:
          responseAttempt.current?.responseKind || ("normal_question" as const),
      };
      mediaControl("playback_buffering", questionId, playbackId);
      const stillCurrent = () =>
        !controller.signal.aborted &&
        stateRef.current.phase === "live" &&
        stateRef.current.connection === "open" &&
        stateRef.current.currentTurnId === questionId;
      cancelPlaybackRef.current = () => {
        if (!playbackFinished)
          telemetryRef.current?.record(
            "tts",
            "cancelled",
            correlation,
            performance.now() - requestedAt,
          );
        controller.abort();
      };
      const done = () => {
        if (controller.signal.aborted) return;
        playbackFinished = true;
        if (
          !playbackStartedAt &&
          responseAttempt.current &&
          questionId &&
          !measuredResponses.current.has(questionId)
        ) {
          measuredResponses.current.add(questionId);
          telemetryRef.current?.record(
            "response_started",
            "success",
            correlation,
          );
        }
        telemetryRef.current?.record(
          "tts",
          playbackFailed ? "failure" : "success",
          correlation,
          performance.now() - requestedAt,
        );
        setPlaying(false);
        setBuffering(false);
        interruptReady.current = false;
        cancelPlaybackRef.current = null;
        mediaControl("playback_finished", questionId, playbackId);
        if (playbackStartedAt)
          track("speech_phase", {
            interview_id: interviewId,
            phase: "playback",
            duration_ms: Math.round(performance.now() - playbackStartedAt),
          });
        if (
          turnId &&
          stateRef.current.currentTurnId === turnId &&
          stateRef.current.phase === "live"
        ) {
          socketRef.current?.send("playback.done", {
            turn_id: turnId,
            session_version: stateRef.current.sessionVersion,
          });
          if (
            modeRef.current === "voice" &&
            userRef.current?.settings.auto_record &&
            !stateRef.current.finishAfterReply
          )
            void beginVoiceRef.current();
        }
      };
      if (!stillCurrent()) return;
      try {
        if (!speechRef.current) throw new Error("语音设置尚未加载");
        if (
          speechRef.current.natural_interruption &&
          speechRef.current.asr === "openai" &&
          modeRef.current === "voice"
        ) {
          await micRef.current?.enablePreRoll(
            true,
            speechRef.current.asr_transport === "realtime" ? 24000 : 16000,
          );
        }
        await startSpeechPlayback(
          text,
          speechRef.current,
          controller.signal,
          done,
          () => {
            playbackFailed = true;
            setNotice("语音播报暂不可用，完整问题已显示，可以开始回答");
          },
          stillCurrent,
          () => {
            if (!stillCurrent()) return;
            setBuffering(false);
            setPlaying(true);
            interruptReady.current =
              !!speechRef.current?.natural_interruption &&
              speechRef.current.asr === "openai" &&
              !!micRef.current?.canInterrupt;
            if (!playbackStartedAt) {
              playbackStartedAt = performance.now();
              telemetryRef.current?.record(
                "tts_download",
                "success",
                correlation,
                playbackStartedAt - requestedAt,
              );
              if (
                responseAttempt.current &&
                questionId &&
                !measuredResponses.current.has(questionId)
              ) {
                measuredResponses.current.add(questionId);
                telemetryRef.current?.record(
                  "response_started",
                  "success",
                  correlation,
                );
              }
              track("speech_phase", {
                interview_id: interviewId,
                phase: "tts_first_audio",
                duration_ms: Math.round(playbackStartedAt - requestedAt),
              });
            }
            mediaControl("playback_started", questionId, playbackId);
          },
          () => {
            if (stillCurrent()) {
              setPlaying(false);
              setBuffering(true);
              mediaControl("playback_buffering", questionId, playbackId);
            }
          },
          interviewId,
        );
      } catch {
        playbackFailed = true;
        telemetryRef.current?.record(
          "tts_download",
          controller.signal.aborted ? "cancelled" : "failure",
          correlation,
          performance.now() - requestedAt,
        );
        if (!controller.signal.aborted) {
          setNotice("语音播报暂不可用，完整问题已显示，可以开始回答");
          done();
        }
      }
    },
    [interviewId, mediaControl, stopPlayback],
  );

  useEffect(() => {
    if (
      state.phase !== "live" ||
      state.turnState !== "awaiting_answer" ||
      !state.currentTurnId ||
      !state.questionText ||
      !speech ||
      state.connection !== "open"
    )
      return;
    if (playedTurn.current === state.currentTurnId) return;
    playedTurn.current = state.currentTurnId;
    const frame = requestAnimationFrame(() => {
      if (speech?.tts === "disabled" || modeRef.current === "text") {
        if (
          responseAttempt.current &&
          state.currentTurnId &&
          !measuredResponses.current.has(state.currentTurnId)
        ) {
          measuredResponses.current.add(state.currentTurnId);
          telemetryRef.current?.record("response_started", "success", {
            attempt_id: responseAttempt.current.attemptId,
            question_turn_id: responseAttempt.current.questionId,
            response_turn_id: state.currentTurnId,
            response_kind: responseAttempt.current.responseKind,
          });
        }
        mediaControl("playback_skipped", state.currentTurnId, null);
        if (
          modeRef.current === "voice" &&
          user?.settings.auto_record &&
          !stateRef.current.finishAfterReply
        )
          void beginVoiceRef.current();
      } else void playback(state.questionText, state.currentTurnId!);
    });
    return () => cancelAnimationFrame(frame);
  }, [
    state.phase,
    state.turnState,
    state.currentTurnId,
    state.questionText,
    state.connection,
    playback,
    mediaControl,
    speech,
    user?.settings.auto_record,
  ]);

  useEffect(() => {
    const anchor = performance.now();
    if (
      state.phase !== "live" ||
      !state.clockRunning ||
      state.turnState === "waiting_model"
    )
      return;
    const timer = setInterval(
      () => setDisplayElapsed(state.elapsedMs + performance.now() - anchor),
      1000,
    );
    return () => clearInterval(timer);
  }, [state.elapsedMs, state.phase, state.turnState, state.clockRunning]);
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden && recordingRef.current) {
        void stopCapture();
        setNotice(
          "页面已进入后台，录音已停止。回来后可以继续回答，面试计时继续。",
        );
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      stopPlayback();
      recognitionRef.current?.abort();
      realtimeRef.current?.abort();
      micRef.current?.release();
    };
  }, [stopCapture, stopPlayback]);

  const switchMode = useCallback(
    async (mode: AnswerMode) => {
      if (
        stateRef.current.turnState === "submitting" ||
        submitting.current ||
        stateRef.current.connection === "reconnecting"
      ) {
        setNotice("请先确认回答是否已保存，再切换作答方式");
        return;
      }
      const pending = stateRef.current;
      if (mode === "text") {
        // Cancel both playing audio and its in-flight download before publishing text mode.
        modeRef.current = "text";
        stopPlayback();
        mediaControl(
          "playback_skipped",
          pending.currentTurnId,
          playbackIdRef.current,
        );
        dispatch({ type: "answer_mode", mode });
      }
      try {
        if (recordingRef.current) await stopCapture();
        if (
          pending.attemptStatus === "active" &&
          pending.attemptId &&
          !audioDraftRef.current
        )
          await socketRef.current?.request(
            "answer.cancel",
            {
              question_turn_id: pending.currentTurnId,
              attempt_id: pending.attemptId,
              session_version: pending.sessionVersion,
            },
            "answer.cancelled",
          );
        if (mode === "text" && voiceRef.current) {
          updateDraft(voiceRef.current);
          setNotice("转写已带入文字草稿，请核对后提交");
        }
        if (mode === "voice" && draftRef.current)
          setNotice("文字草稿已保留，新的语音回答不会自动合并草稿");
        modeRef.current = mode;
        dispatch({ type: "answer_mode", mode });
      } catch (error) {
        dispatch({
          type: "error",
          message: error instanceof Error ? error.message : "切换未完成",
        });
      }
    },
    [mediaControl, stopCapture, stopPlayback, updateDraft],
  );

  const start = useCallback(
    async (mode: AnswerMode) => {
      setStarting(true);
      try {
        if (mode === "voice" && !(await checkMicrophone())) return;
        await updateMe({
          settings: { save_audio: saveAudioRef.current },
        });
        modeRef.current = mode;
        dispatch({ type: "answer_mode", mode });
        if (
          !socketRef.current?.send("session.start", {
            answer_mode: mode,
            save_audio: saveAudioRef.current,
          })
        )
          throw new Error("正在建立面试连接，请稍后点击开始");
        track("interview_started", { interview_id: interviewId, mode });
      } catch (error) {
        dispatch({
          type: "error",
          message: error instanceof Error ? error.message : "未能开始面试",
        });
      } finally {
        setStarting(false);
      }
    },
    [checkMicrophone, interviewId],
  );

  const end = useCallback(async () => {
    stopPlayback();
    await stopCapture(true);
    audioDraftRef.current = null;
    setRecoverableAudio(false);
    void clearAudioDraft(interviewId).catch(() => {});
    updateDraft("");
    voiceRef.current = "";
    setVoiceText("");
    await endInterview(interviewId, { reason: "user_end" });
    dispatch({
      type: "server",
      message: {
        type: "session.completed",
        seq: 0,
        data: { end_reason: "user_end", report_status: "generating" },
      },
    });
    void refetchInterview();
  }, [interviewId, refetchInterview, stopCapture, stopPlayback, updateDraft]);

  const retryModel = useCallback(
    async (modelConfigId?: string) => {
      await resumeInterview(interviewId, {
        request_id: crypto.randomUUID(),
        session_version: stateRef.current.sessionVersion,
        model_config_id: modelConfigId || null,
      });
      socketRef.current?.send("session.resume", {
        last_seq: stateRef.current.lastSeq,
      });
    },
    [interviewId],
  );
  return {
    state,
    interview,
    user,
    speech,
    interviewError,
    draft,
    updateDraft,
    voiceText,
    recording,
    playing,
    buffering,
    recoverableAudio,
    level,
    quietRemaining,
    micLabel,
    notice,
    setNotice,
    answerDuration,
    displayElapsed:
      state.turnState === "waiting_model" || !state.clockRunning
        ? state.elapsedMs
        : Math.max(state.elapsedMs, displayElapsed),
    starting,
    saveAudio,
    setSaveAudio,
    checkMicrophone,
    start,
    startText,
    beginVoice,
    submitVoice,
    submitText,
    switchMode,
    end,
    retryModel,
    refreshTranscript,
    sync: () => {
      socketRef.current?.send("session.resume", {
        last_seq: stateRef.current.lastSeq,
      });
      void refreshTranscript();
    },
    clearError: () => dispatch({ type: "clear_error" }),
    control,
    think: async () => {
      stopPlayback();
      detectorRef.current?.reset();
      await control("thinking");
      setQuietRemaining(null);
    },
    resumeThinking: async () => {
      await control("continue");
      detectorRef.current?.reset();
    },
    discardAudio: () => {
      audioDraftRef.current = null;
      setRecoverableAudio(false);
      void clearAudioDraft(interviewId).catch(() => {});
    },
    replay: () => playback(stateRef.current.questionText),
    skipPlayback: () => {
      stopPlayback();
      mediaControl(
        "playback_skipped",
        stateRef.current.currentTurnId,
        playbackIdRef.current,
      );
      socketRef.current?.send("playback.done", {
        turn_id: stateRef.current.currentTurnId,
        session_version: stateRef.current.sessionVersion,
      });
    },
    continueSpeaking: () => {
      detectorRef.current?.reset();
      setQuietRemaining(null);
    },
  };
}
