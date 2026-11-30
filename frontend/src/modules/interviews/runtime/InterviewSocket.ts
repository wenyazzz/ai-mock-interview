import { createInterviewTicket } from "@/modules/interviews/api";
import type {
  ConnectionStatus,
  ServerMessage,
} from "@/modules/interviews/types";

type Pending = {
  resolve: (data: Record<string, unknown>) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
  responseType: string;
  attemptId: string | null;
};
export class InterviewSocket {
  private ws: WebSocket | null = null;
  private disposed = false;
  private retry = 0;
  private lastSeq = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  private pending = new Map<string, Pending>();
  private lastPong = Date.now();
  constructor(
    private interviewId: string,
    private onMessage: (message: ServerMessage) => void,
    private onConnection: (status: ConnectionStatus, message?: string) => void,
  ) {}

  async connect(): Promise<void> {
    if (this.disposed) return;
    this.onConnection(this.retry ? "reconnecting" : "connecting");
    try {
      const { ticket } = await createInterviewTicket(this.interviewId, {
        purpose: "interview",
      });
      if (this.disposed) return;
      const origin = `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`;
      const ws = new WebSocket(
        `${origin}/ws/interviews/${this.interviewId}?ticket=${encodeURIComponent(ticket)}`,
      );
      this.ws = ws;
      ws.onopen = () => {
        this.retry = 0;
        this.lastPong = Date.now();
        this.onConnection("open");
        this.send("session.resume", { last_seq: this.lastSeq });
        this.heartbeat = setInterval(() => {
          if (Date.now() - this.lastPong > 45_000) {
            ws.close();
            return;
          }
          this.send("ping", { ts: Date.now() });
        }, 15_000);
      };
      ws.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        let message: ServerMessage;
        try {
          message = JSON.parse(event.data);
        } catch {
          return;
        }
        if (
          !message ||
          typeof message.type !== "string" ||
          !message.data ||
          typeof message.data !== "object"
        )
          return;
        if (message.type === "pong") this.lastPong = Date.now();
        this.lastSeq = Math.max(this.lastSeq, message.seq || 0);
        const id =
          typeof message.data.client_msg_id === "string"
            ? message.data.client_msg_id
            : null;
        const attemptId =
          typeof message.data.attempt_id === "string"
            ? message.data.attempt_id
            : null;
        for (const [pendingId, pending] of this.pending) {
          const matches =
            id === pendingId ||
            (!id && attemptId !== null && pending.attemptId === attemptId);
          if (!matches) continue;
          if (
            message.type === "error" ||
            message.type === pending.responseType ||
            message.type === "answer.accepted"
          ) {
            clearTimeout(pending.timer);
            this.pending.delete(pendingId);
            if (message.type === "error") {
              pending.reject(
                new Error(String(message.data.message || "操作未完成")),
              );
              // A rejected submission must leave the local submitting state via an
              // authoritative snapshot, including when the reply was already saved.
              this.send("session.resume", { last_seq: this.lastSeq });
            } else if (message.type !== pending.responseType) {
              pending.reject(
                new Error("服务端已确认这份回答保存，请同步当前问题后继续"),
              );
              this.send("session.resume", { last_seq: this.lastSeq });
            } else pending.resolve(message.data);
          }
        }
        this.onMessage(message);
      };
      ws.onerror = () => {
        this.onConnection("reconnecting");
      };
      ws.onclose = (event) => {
        if (this.heartbeat) clearInterval(this.heartbeat);
        this.heartbeat = null;
        this.rejectPending("连接中断，正在确认回答是否保存");
        if (this.disposed) return;
        if ([4001, 4004, 4009].includes(event.code)) {
          this.disposed = true;
          this.onConnection(
            "closed",
            event.code === 4001
              ? "面试已在其他窗口继续"
              : event.code === 4009
                ? "面试已结束"
                : "面试不存在或无法访问",
          );
          return;
        }
        this.scheduleReconnect();
      };
    } catch (error) {
      if (this.disposed) return;
      this.onConnection(
        "reconnecting",
        error instanceof Error ? error.message : "正在重新连接",
      );
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer || this.disposed) return;
    const delay = [1000, 2000, 4000, 8000][Math.min(this.retry, 4)] || 10_000;
    this.retry++;
    this.onConnection("reconnecting");
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.connect();
    }, delay);
  }
  send(
    type: string,
    data: Record<string, unknown> = {},
    clientMsgId = crypto.randomUUID(),
  ): boolean {
    if (this.ws?.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify({ type, client_msg_id: clientMsgId, data }));
    return true;
  }
  request(
    type: string,
    data: Record<string, unknown>,
    responseType: string,
    timeoutMs = 15_000,
  ): Promise<Record<string, unknown>> {
    const id = crypto.randomUUID();
    return new Promise((resolve, reject) => {
      const pending: Pending = {
        resolve,
        reject,
        responseType,
        attemptId: typeof data.attempt_id === "string" ? data.attempt_id : null,
        timer: setTimeout(() => {
          this.pending.delete(id);
          reject(new Error("未收到提交回执，正在同步服务端状态"));
          this.send("session.resume", { last_seq: this.lastSeq });
        }, timeoutMs),
      };
      this.pending.set(id, pending);
      if (!this.send(type, data, id)) {
        clearTimeout(pending.timer);
        this.pending.delete(id);
        reject(new Error("网络中断，正在确认回答是否保存"));
      }
    });
  }
  private rejectPending(message: string): void {
    for (const pending of new Set(this.pending.values())) {
      clearTimeout(pending.timer);
      pending.reject(new Error(message));
    }
    this.pending.clear();
  }
  close(): void {
    this.disposed = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    if (this.heartbeat) clearInterval(this.heartbeat);
    this.rejectPending("会话已关闭");
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
    }
    this.ws = null;
  }
}
