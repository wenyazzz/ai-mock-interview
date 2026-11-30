"use client";
import "@/modules/interviews/components/room.css";
import type { Turn } from "@/modules/interviews/types";
import { Bot, X } from "lucide-react";
import { useEffect, useRef } from "react";

export function Transcript({
  turns,
  onClose,
}: {
  turns: Turn[];
  onClose: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  useEffect(() => {
    if (atBottom.current && container.current)
      container.current.scrollTop = container.current.scrollHeight;
  }, [turns]);
  return (
    <aside className="transcript" aria-label="对话记录">
      <div className="transcript-head">
        <span>
          对话记录 <span className="muted small">{turns.length} 条</span>
        </span>
        <button
          className="btn btn-ghost btn-icon"
          onClick={onClose}
          aria-label="收起对话记录"
        >
          <X />
        </button>
      </div>
      <div
        className="transcript-body"
        ref={container}
        onScroll={() => {
          const el = container.current;
          if (el)
            atBottom.current =
              el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
      >
        {!turns.length && (
          <p className="muted small">
            开始后，已提交的问题和回答会显示在这里。
          </p>
        )}
        {turns.map((turn) => (
          <div
            key={turn.id}
            className={`chat-item ${turn.role === "candidate" && turn.kind !== "no_input" ? "candidate" : ""}`}
          >
            <div className="chat-role">
              {turn.role === "interviewer" ? (
                <Bot size={14} />
              ) : (
                <span className="chat-you">
                  {turn.kind === "no_input" ? "·" : "你"}
                </span>
              )}
              {turn.kind === "no_input"
                ? "系统提示"
                : turn.role === "interviewer"
                  ? "AI 面试官"
                  : "我的回答"}
              {turn.kind === "follow_up" && (
                <span className="badge badge-outline">追问</span>
              )}
            </div>
            <p className="chat-bubble">{turn.content}</p>
            {turn.audio_url && (
              <audio
                controls
                preload="none"
                src={turn.audio_url}
                aria-label="播放这次回答的录音"
              />
            )}
          </div>
        ))}
      </div>
    </aside>
  );
}
