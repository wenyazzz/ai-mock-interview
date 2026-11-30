export interface RecognitionResult {
  readonly isFinal: boolean;
  readonly length: number;
  readonly [index: number]: { transcript: string; confidence: number };
}
export interface RecognitionEvent extends Event {
  readonly resultIndex: number;
  readonly results: { length: number; [index: number]: RecognitionResult };
}
export interface SpeechRecognizer extends EventTarget {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: Event & { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechRecognizer;
  webkitSpeechRecognition?: new () => SpeechRecognizer;
};

export const speechCapabilities = () => {
  if (typeof window === "undefined")
    return {
      mic: false,
      recognition: false,
      synthesis: false,
      recording: false,
    };
  const w = window as SpeechWindow;
  return {
    mic: !!navigator.mediaDevices?.getUserMedia,
    recognition: !!(w.SpeechRecognition || w.webkitSpeechRecognition),
    synthesis: "speechSynthesis" in w,
    recording: "MediaRecorder" in w,
  };
};

export class BrowserRecognition {
  private recognition: SpeechRecognizer | null = null;
  private active = false;
  private text = "";
  private settledText = "";
  private prefix = "";
  get draftText(): string {
    return this.text;
  }
  start(
    onText: (text: string, final: boolean) => void,
    onError: (message: string) => void,
  ): void {
    const w = window as SpeechWindow;
    const Constructor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Constructor)
      throw new Error("当前浏览器不支持语音识别，请使用文字作答");
    this.text = "";
    this.settledText = "";
    this.prefix = "";
    this.active = true;
    const recognition = new Constructor();
    this.recognition = recognition;
    recognition.lang = "zh-CN";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onresult = (event) => {
      let finalText = "",
        interim = "";
      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) finalText += result[0].transcript;
        else interim += result[0].transcript;
      }
      this.settledText = `${this.prefix}${finalText}`;
      this.text = `${this.settledText}${interim}`;
      onText(this.text, !interim);
    };
    recognition.onerror = (event) => {
      if (
        !this.active ||
        event.error === "no-speech" ||
        event.error === "aborted"
      )
        return;
      this.active = false;
      onError(
        event.error === "not-allowed"
          ? "麦克风或语音识别权限被拒绝，可以改用文字作答"
          : "浏览器语音识别暂不可用，已有转写已保留，请改用文字作答",
      );
    };
    recognition.onend = () => {
      if (this.active) {
        try {
          // Each restarted browser session resets result indices.
          this.prefix = this.settledText;
          recognition.start();
        } catch {
          this.active = false;
          onError("语音识别已停止，已有转写已保留，请改用文字作答");
        }
      }
    };
    recognition.start();
  }
  async stop(): Promise<string> {
    this.active = false;
    if (!this.recognition) return this.settledText;
    this.recognition.stop();
    // Final browser ASR results may arrive after stop; allow the last phrase to settle.
    await new Promise<void>((resolve) => setTimeout(resolve, 250));
    return this.settledText;
  }
  abort(): void {
    this.active = false;
    this.recognition?.abort();
    this.recognition = null;
  }
}

export function speakText(
  text: string,
  onFinished: () => void,
  voicePreference = "default",
  onStarted?: () => void,
): () => void {
  if (!speechCapabilities().synthesis) {
    onFinished();
    return () => {};
  }
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "zh-CN";
  utterance.rate = 1.02;
  const voices = speechSynthesis
    .getVoices()
    .filter((voice) => voice.lang.startsWith("zh"));
  if (voices.length)
    utterance.voice =
      voices.find(
        (voice) =>
          voice.voiceURI === voicePreference || voice.name === voicePreference,
      ) ||
      voices.find((voice) => voice.default) ||
      voices[0];
  let finished = false;
  const done = () => {
    if (!finished) {
      finished = true;
      clearTimeout(timer);
      onFinished();
    }
  };
  const timer = setTimeout(
    () => {
      speechSynthesis.cancel();
      done();
    },
    Math.min(60_000, Math.max(6000, text.length * 500 + 4000)),
  );
  utterance.onend = done;
  utterance.onerror = done;
  utterance.onstart = () => onStarted?.();
  speechSynthesis.speak(utterance);
  return () => {
    finished = true;
    clearTimeout(timer);
    speechSynthesis.cancel();
  };
}

export class Microphone {
  stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private meterTimer: ReturnType<typeof setInterval> | null = null;
  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private mimeType = "";
  private onLevel: ((rms: number) => void) | null = null;
  private recordStartedAt = 0;
  private pcmNode: AudioWorkletNode | null = null;
  private pcmRecording = false;
  private pcmChunks: Int16Array[] = [];
  private preRoll: Int16Array[] = [];
  private source: MediaStreamAudioSourceNode | null = null;
  private pcmRate = 16000;
  private onPcm: ((frame: Int16Array) => void) | null = null;
  noiseFloor = 0.01;

  async prepare(
    onLevel: (rms: number) => void,
    onLost: () => void,
  ): Promise<string> {
    if (this.stream) {
      this.onLevel = onLevel;
      return this.stream.getAudioTracks()[0]?.label || "麦克风";
    }
    if (!speechCapabilities().mic)
      throw new Error(
        "当前环境无法使用麦克风，请在 localhost 或 HTTPS 下打开，或改用文字作答",
      );
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const track = this.stream.getAudioTracks()[0];
    track.onended = onLost;
    this.context = new AudioContext();
    await this.context.resume();
    const source = this.context.createMediaStreamSource(this.stream);
    this.source = source;
    this.analyser = this.context.createAnalyser();
    this.analyser.fftSize = 1024;
    source.connect(this.analyser);
    this.onLevel = onLevel;
    const samples = new Float32Array(this.analyser.fftSize);
    const calibration: number[] = [];
    this.meterTimer = setInterval(() => {
      if (!this.analyser) return;
      this.analyser.getFloatTimeDomainData(samples);
      const rms = Math.sqrt(
        samples.reduce((sum, value) => sum + value * value, 0) / samples.length,
      );
      if (calibration.length < 10) {
        calibration.push(rms);
        if (calibration.length === 10)
          this.noiseFloor = Math.max(
            0.008,
            (calibration.reduce((sum, value) => sum + value, 0) /
              calibration.length) *
              2.5,
          );
      }
      this.onLevel?.(rms);
    }, 80);
    return track.label || "默认麦克风";
  }
  get canInterrupt(): boolean {
    return (
      !!this.pcmNode &&
      this.stream?.getAudioTracks()[0]?.getSettings().echoCancellation === true
    );
  }
  async enablePreRoll(
    requireEchoCancellation = true,
    sampleRate = 16000,
  ): Promise<boolean> {
    if (!this.context || !this.source || !this.context.audioWorklet)
      return false;
    if (this.pcmNode) {
      if (this.pcmRate !== sampleRate && !this.pcmRecording) {
        this.pcmRate = sampleRate;
        this.preRoll = [];
        this.pcmNode.port.postMessage({
          type: "active",
          value: true,
          sampleRate,
        });
      }
      return !requireEchoCancellation || this.canInterrupt;
    }
    if (
      requireEchoCancellation &&
      this.stream?.getAudioTracks()[0]?.getSettings().echoCancellation !== true
    )
      return false;
    try {
      await this.context.audioWorklet.addModule("/worklets/pcm-recorder.js");
      const node = new AudioWorkletNode(this.context, "pcm-recorder");
      const silent = this.context.createGain();
      silent.gain.value = 0;
      this.source.connect(node);
      node.connect(silent).connect(this.context.destination);
      node.port.onmessage = (
        event: MessageEvent<{ type: string; buffer?: ArrayBuffer }>,
      ) => {
        if (event.data.type !== "pcm" || !event.data.buffer) return;
        const frame = new Int16Array(event.data.buffer);
        if (this.pcmRecording) {
          // 6,000 × 40 ms includes pre-roll and connection setup capture.
          if (this.pcmChunks.length >= 6000) return;
          this.pcmChunks.push(frame);
          this.onPcm?.(frame);
        } else {
          this.preRoll.push(frame);
          if (this.preRoll.length > 12) this.preRoll.shift();
        }
      };
      this.pcmRate = sampleRate;
      node.port.postMessage({ type: "active", value: true, sampleRate });
      this.pcmNode = node;
      return true;
    } catch {
      return false;
    }
  }
  get recordingElapsedMs(): number {
    return this.pcmRecording || this.recorder?.state === "recording"
      ? Math.max(0, performance.now() - this.recordStartedAt)
      : 0;
  }
  attachPcm(onFrame: ((frame: Int16Array) => void) | null): void {
    this.onPcm = onFrame;
    if (onFrame && this.pcmRecording)
      for (const frame of this.pcmChunks) onFrame(frame);
  }
  startRecording(): void {
    if (!this.stream) return;
    if (this.pcmNode) {
      if (this.pcmRecording) return;
      this.pcmChunks = [...this.preRoll];
      this.preRoll = [];
      this.pcmRecording = true;
      this.recordStartedAt = performance.now() - this.pcmChunks.length * 40;
      if (this.onPcm) for (const frame of this.pcmChunks) this.onPcm(frame);
      return;
    }
    if (!speechCapabilities().recording) return;
    if (this.recorder?.state === "recording") return;
    this.chunks = [];
    this.recordStartedAt = performance.now();
    this.mimeType =
      ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(
        (type) => MediaRecorder.isTypeSupported(type),
      ) || "";
    this.recorder = new MediaRecorder(
      this.stream,
      this.mimeType ? { mimeType: this.mimeType } : undefined,
    );
    this.recorder.ondataavailable = (event) => {
      if (event.data.size) this.chunks.push(event.data);
    };
    this.recorder.start(500);
  }
  async stopRecording(): Promise<{ blob: Blob; durationMs: number } | null> {
    if (this.pcmRecording) {
      this.pcmRecording = false;
      this.onPcm = null;
      const chunks = this.pcmChunks.slice(-6000);
      this.pcmChunks = [];
      const length = chunks.reduce((total, frame) => total + frame.length, 0);
      const buffer = new ArrayBuffer(44 + length * 2);
      const view = new DataView(buffer);
      const word = (offset: number, value: string) => {
        for (let i = 0; i < value.length; i++)
          view.setUint8(offset + i, value.charCodeAt(i));
      };
      word(0, "RIFF");
      view.setUint32(4, 36 + length * 2, true);
      word(8, "WAVE");
      word(12, "fmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, this.pcmRate, true);
      view.setUint32(28, this.pcmRate * 2, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      word(36, "data");
      view.setUint32(40, length * 2, true);
      let offset = 44;
      for (const frame of chunks)
        for (const sample of frame) {
          view.setInt16(offset, sample, true);
          offset += 2;
        }
      return {
        blob: new Blob([buffer], { type: "audio/wav" }),
        durationMs: Math.round((length / this.pcmRate) * 1000),
      };
    }
    const recorder = this.recorder;
    if (!recorder || recorder.state === "inactive") return null;
    const durationMs = Math.round(performance.now() - this.recordStartedAt);
    const blob = await new Promise<Blob>((resolve) => {
      recorder.onstop = () =>
        resolve(
          new Blob(this.chunks, {
            type: recorder.mimeType || this.mimeType || "audio/webm",
          }),
        );
      recorder.stop();
    });
    this.recorder = null;
    this.chunks = [];
    return { blob, durationMs };
  }
  async discardRecording(): Promise<void> {
    await this.stopRecording();
    this.chunks = [];
  }
  release(): void {
    if (this.meterTimer) clearInterval(this.meterTimer);
    if (this.recorder?.state === "recording") this.recorder.stop();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    void this.context?.close();
    this.context = null;
    this.analyser = null;
    this.pcmNode?.port.postMessage({ type: "active", value: false });
    this.pcmNode?.disconnect();
    this.pcmNode = null;
    this.pcmChunks = [];
    this.preRoll = [];
    this.pcmRecording = false;
    this.source = null;
    this.onPcm = null;
  }
}
