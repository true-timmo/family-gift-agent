// Spracheingabe: Aufnahme übers Mikrofon (iPhone: MP4/AAC, Android: WebM/Opus). Daraus macht der Server Text.

export const MAX_SECONDS = 120;    // danach endet die Aufnahme von selbst
export const MIN_SECONDS = 0.7;    // kürzer = wohl aus Versehen getippt

// Reihenfolge = Vorliebe; Safari kann (je nach Version) nur MP4
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

/** Erstes Aufnahmeformat, das der Browser kann – undefined = Browser entscheidet selbst. */
export function pickMimeType(isSupported: (type: string) => boolean): string | undefined {
  return TYPES.find((type) => isSupported(type));
}

/** 75 → "1:15" */
export function formatDuration(seconds: number): string {
  const s = Math.floor(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function canRecord(): boolean {
  return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

/** Verständliche Meldung, wenn das Mikrofon nicht startet. */
export function microphoneError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "Die App darf das Mikrofon nicht benutzen. Bitte in den Einstellungen des Browsers erlauben.";
  }
  if (name === "NotFoundError") return "Es wurde kein Mikrofon gefunden.";
  return "Das Mikrofon ließ sich nicht starten.";
}

/** Lautstärke 0…1 aus den Rohdaten des Analysers (128 = Stille), etwas verstärkt, damit Sprache gut sichtbar ist. */
export function loudness(samples: Uint8Array): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (const sample of samples) sum += ((sample - 128) / 128) ** 2;
  return Math.min(1, Math.sqrt(sum / samples.length) * 4);
}

export interface Recording {
  blob: Blob;
  seconds: number;
}

export class VoiceRecorder {
  private recorder: MediaRecorder | null = null;
  private stream: MediaStream | null = null;
  private chunks: Blob[] = [];
  private startedAt = 0;
  private timer = 0;
  private finished: ((recording: Recording | null) => void) | null = null;
  private audio: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private samples = new Uint8Array(0);

  get recording(): boolean { return this.recorder !== null; }

  /** Startet die Aufnahme. onTick bekommt jede Sekunde die Dauer; nach MAX_SECONDS endet sie von selbst. */
  async start(onTick: (seconds: number) => void, onLimit: () => void): Promise<void> {
    // Für die Pegelanzeige; iPhone verlangt, dass das noch direkt beim Tippen passiert (vor dem ersten await)
    try { this.audio = new AudioContext(); } catch { this.audio = null; }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      this.release();
      throw e;
    }
    this.listen(this.stream);
    const mimeType = pickMimeType((type) => MediaRecorder.isTypeSupported(type));
    const recorder = new MediaRecorder(this.stream, mimeType ? { mimeType } : {});
    this.chunks = [];
    recorder.addEventListener("dataavailable", (e) => { if (e.data.size) this.chunks.push(e.data); });
    recorder.addEventListener("stop", () => {
      const seconds = (Date.now() - this.startedAt) / 1000;
      const blob = new Blob(this.chunks, { type: recorder.mimeType || mimeType || "audio/mp4" });
      this.release();
      this.finished?.({ blob, seconds });
      this.finished = null;
    });
    recorder.start();
    this.recorder = recorder;
    this.startedAt = Date.now();
    this.timer = window.setInterval(() => {
      const seconds = (Date.now() - this.startedAt) / 1000;
      onTick(seconds);
      if (seconds >= MAX_SECONDS) onLimit();
    }, 250);
  }

  /** Beendet die Aufnahme und liefert sie (null, wenn gar keine lief). */
  stop(): Promise<Recording | null> {
    const recorder = this.recorder;
    if (!recorder) return Promise.resolve(null);
    return new Promise((resolve) => {
      this.finished = resolve;
      recorder.stop();
    });
  }

  /** Aktuelle Lautstärke 0…1 – für die Pegelanzeige während der Aufnahme. */
  level(): number {
    if (!this.analyser) return 0;
    this.analyser.getByteTimeDomainData(this.samples);
    return loudness(this.samples);
  }

  /** Aufnahme verwerfen. */
  cancel(): void {
    this.finished = null;
    this.recorder?.stop();
    this.release();
  }

  private listen(stream: MediaStream): void {
    if (!this.audio) return;
    try {
      void this.audio.resume();
      this.analyser = this.audio.createAnalyser();
      this.analyser.fftSize = 512;
      this.samples = new Uint8Array(this.analyser.fftSize);
      this.audio.createMediaStreamSource(stream).connect(this.analyser);   // nur messen, nicht abspielen
    } catch {
      this.analyser = null;          // ohne Pegelanzeige geht die Aufnahme trotzdem
    }
  }

  private release(): void {
    window.clearInterval(this.timer);
    void this.audio?.close().catch(() => undefined);
    this.audio = null;
    this.analyser = null;
    this.stream?.getTracks().forEach((track) => track.stop());   // sonst bleibt die Mikrofon-Anzeige an
    this.stream = null;
    this.recorder = null;
  }
}

export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}
