import { createSpeechTicket } from "@/modules/interviews/api";

type Segment = {
  id: string;
  previous: string | null;
  final?: string;
  delta: string;
  committed?: boolean;
};
export class StableTranscripts {
  private items = new Map<string, Segment>();
  private seen = new Set<number>();
  apply(event: {
    seq: number;
    type: string;
    item_id?: string;
    previous_item_id?: string | null;
    text?: string;
    delta?: string;
  }): { text: string; stable: boolean } | null {
    if (this.seen.has(event.seq) || !event.item_id) return null;
    this.seen.add(event.seq);
    const item = this.items.get(event.item_id) || {
      id: event.item_id,
      previous: null,
      delta: "",
    };
    if (event.type === "committed") {
      item.previous = event.previous_item_id || null;
      item.committed = true;
    }
    if (event.type === "delta" && item.final === undefined)
      item.delta += event.delta || "";
    if (event.type === "final" && item.final === undefined)
      item.final = event.text || "";
    this.items.set(item.id, item);
    const pending = new Set(this.items.keys());
    const ordered: Segment[] = [];
    while (pending.size) {
      const next = [...this.items.values()].find(
        (value) => pending.has(value.id) && !pending.has(value.previous || ""),
      );
      if (!next) break;
      ordered.push(next);
      pending.delete(next.id);
    }
    return {
      text: ordered.map((value) => value.final ?? value.delta).join(""),
      stable:
        ordered.length > 0 &&
        ordered.every((value) => value.committed && value.final !== undefined),
    };
  }
}

export class RealtimeRecognition {
  private socket: WebSocket | null = null;
  private generationId: string | null = null;
  private segments = new StableTranscripts();
  private sequence = 0;
  private closed = false;
  private committing = false;
  private finalWait: {
    resolve: (text: string) => void;
    reject: (error: Error) => void;
  } | null = null;
  async start(
    interviewId: string,
    attempt: { questionId: string; attemptId: string; version: number },
    onText: (text: string, stable: boolean) => void,
    onError: (message: string) => void,
    onSpeechEnd?: () => void,
  ): Promise<void> {
    const { ticket } = await createSpeechTicket(interviewId, {
      question_turn_id: attempt.questionId,
      attempt_id: attempt.attemptId,
      session_version: attempt.version,
    });
    if (this.closed) throw new DOMException("实时录音已取消", "AbortError");
    const origin = `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}`;
    const socket = new WebSocket(
      `${origin}/ws/interviews/${interviewId}/speech?ticket=${encodeURIComponent(ticket)}`,
    );
    this.socket = socket;
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new Error("实时识别连接超时"));
        socket.close();
      }, 15_000);
      let ready = false;
      const fail = (message: string) => {
        clearTimeout(timer);
        const error = new Error(message);
        if (!ready) reject(error);
        else if (!this.closed) onError(message);
        this.finalWait?.reject(error);
        this.finalWait = null;
      };
      socket.onmessage = (message) => {
        if (this.closed || typeof message.data !== "string") return;
        let event;
        try {
          event = JSON.parse(message.data);
        } catch {
          return;
        }
        if (
          event.attempt_id !== attempt.attemptId ||
          event.question_turn_id !== attempt.questionId
        )
          return;
        if (this.generationId && event.generation_id !== this.generationId)
          return;
        this.generationId = event.generation_id;
        if (event.type === "ready") {
          ready = true;
          clearTimeout(timer);
          resolve();
        }
        if (["committed", "delta", "final"].includes(event.type)) {
          const text = this.segments.apply(event);
          if (text) onText(text.text, text.stable);
        }
        if (event.type === "speech_stopped") onSpeechEnd?.();
        if (event.type === "complete" && this.committing) {
          this.finalWait?.resolve(String(event.transcript || ""));
          this.finalWait = null;
          this.closed = true;
          socket.close();
        }
        if (event.type === "error")
          fail("实时识别未完成，已有字幕和录音已保留");
      };
      socket.onerror = () => fail("无法连接实时识别服务，已有录音已保留");
      socket.onclose = () => {
        if (!this.closed) fail("实时识别连接中断，已有字幕和录音已保留");
      };
    });
  }
  append(frame: Int16Array): void {
    if (
      this.closed ||
      this.committing ||
      this.socket?.readyState !== WebSocket.OPEN
    )
      return;
    if (this.socket.bufferedAmount > 96000 * 3) {
      this.abort();
      throw new Error("实时识别网络积压，录音已保留");
    }
    this.sequence++;
    this.socket.send(new Int16Array(frame).buffer);
  }
  async stop(): Promise<string> {
    if (this.closed || this.socket?.readyState !== WebSocket.OPEN)
      throw new Error("实时识别已断开，请重试保留录音或使用文字");
    this.committing = true;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.finalWait = null;
        this.abort();
        reject(new Error("实时识别收尾超时，录音与字幕已保留"));
      }, 18_000);
      this.finalWait = {
        resolve: (text) => {
          clearTimeout(timer);
          resolve(text);
        },
        reject: (error) => {
          clearTimeout(timer);
          reject(error);
        },
      };
      this.socket!.send(
        JSON.stringify({ type: "commit", last_seq: this.sequence }),
      );
    });
  }
  abort(): void {
    this.closed = true;
    if (this.socket?.readyState === WebSocket.OPEN)
      this.socket.send(JSON.stringify({ type: "cancel" }));
    this.socket?.close();
    this.socket = null;
    this.finalWait?.reject(new DOMException("实时录音已取消", "AbortError"));
    this.finalWait = null;
  }
}
