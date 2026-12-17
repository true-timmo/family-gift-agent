// Chat: Verlauf anzeigen, Nachricht senden, Antwort live mitlesen.
import type { Api, ChatMessage } from "../api.ts";
import { ApiError } from "../api.ts";
import { render } from "lit-html";
import { tableLayoutFor } from "../markdown.ts";
import { shrinkPhoto } from "../photo.ts";
import { View } from "../view.ts";
import { blobToDataUrl, canRecord, formatDuration, microphoneError, MIN_SECONDS, VoiceRecorder } from "../voice.ts";
import { Waveform } from "../waveform.ts";
import { type Attachment, attachmentTemplate, type Message, messagesTemplate } from "./chat.templates.ts";

const TOOL_LABELS: Record<string, string> = {
  wunsch_hinzufuegen: "Wunsch gespeichert", wuensche_anzeigen: "Liste angesehen",
  reservieren: "Reserviert", reservierung_aufheben: "Reservierung aufgehoben",
  meine_reservierungen: "Reservierungen angesehen", wunsch_bearbeiten: "Wunsch geändert",
  wunsch_entfernen: "Wunsch entfernt", personen_auflisten: "Familie angesehen",
  rueckfrage_stellen: "Rückfrage geschickt", rueckfrage_beantworten: "Rückfrage beantwortet",
  wunschliste_mailen: "Liste per Mail geschickt", geburtstag_eintragen: "Geburtstag gespeichert",
  geburtstage_anzeigen: "Geburtstage angesehen",
};

interface ChatState {
  messages: Message[];
}

export interface ChatElements {
  messages: HTMLElement;
  form: HTMLFormElement;
  input: HTMLTextAreaElement;
  send: HTMLButtonElement;
  photoButton: HTMLButtonElement;
  photoInput: HTMLInputElement;
  attachment: HTMLElement;
  micButton: HTMLButtonElement;
  voiceStatus: HTMLElement;
  recordingBar: HTMLElement;     // ersetzt während der Aufnahme das Eingabefeld
  wave: HTMLCanvasElement;
  recordingTime: HTMLElement;
}

type Voice = "idle" | "recording" | "working";

/** Handy/Tablet: Fokus aufs Eingabefeld klappt dort die Tastatur auf. */
const isTouch = () => matchMedia("(pointer: coarse)").matches;

export class ChatView extends View<ChatState> {
  private readonly api: Api;
  private readonly el: ChatElements;
  private attachment: Attachment = null;
  private readonly recorder = new VoiceRecorder();
  private voice: Voice = "idle";
  private readonly waveform: Waveform;

  constructor(el: ChatElements, api: Api) {
    super(el.messages, { messages: [] });
    this.el = el;
    this.api = api;
    this.waveform = new Waveform(el.wave);
    el.form.addEventListener("submit", (e) => { e.preventDefault(); this.send(); });
    el.input.addEventListener("input", () => this.fitInput());
    // Auf dem Handy bietet das System selbst „Foto aufnehmen“ oder „Fotomediathek“ an
    // Während der Aufnahme wird aus der Kamera ein ✕ zum Verwerfen
    el.photoButton.addEventListener("click", () => {
      if (this.voice === "recording") this.cancelRecording();
      else {
        el.photoInput.click();
        // Auf dem Handy bleibt nach der Galerie sonst der Fokusrahmen am Knopf hängen
        if (isTouch()) el.photoButton.blur();
      }
    });
    el.photoInput.addEventListener("change", () => {
      const file = el.photoInput.files?.[0];
      el.photoInput.value = "";      // dasselbe Foto lässt sich so erneut auswählen
      if (file) void this.attach(file);
    });
    // Spracheingabe: einmal tippen = Aufnahme starten, nochmal tippen (✓) = fertig
    el.micButton.hidden = !canRecord();
    el.micButton.addEventListener("click", () => void this.toggleRecording());
    el.input.addEventListener("keydown", (e) => {
      // Enter sendet am Computer; auf dem Handy (Touch) gibt Enter eine neue Zeile
      if (e.key === "Enter" && !e.shiftKey && !isTouch()) {
        e.preventDefault();
        el.form.requestSubmit();
      }
    });
  }

  load(history: ChatMessage[]): void {
    let question = "";
    this.update({
      messages: history.map((m) => {
        if (m.role === "user") question = m.content;
        return { role: m.role, text: m.content, tables: tableLayoutFor(question) };
      }),
    });
    this.el.input.focus();
  }

  async clear(): Promise<void> {
    if (!confirm("Chatverlauf leeren? Wünsche und Reservierungen bleiben erhalten.")) return;
    await this.api.clearChat();
    this.update({ messages: [] });
  }

  /** Text ins Eingabefeld legen (z.B. aus der Familienliste oder den Beispielen). */
  setDraft(text: string): void {
    this.el.input.value = text;
    this.fitInput();
    this.el.input.focus();
  }

  protected template() {
    return messagesTemplate(this.state.messages, (example) => this.setDraft(example.replace(" …", " ")));
  }

  protected override update(patch: Partial<ChatState>): void {
    super.update(patch);
    this.root.scrollTop = this.root.scrollHeight;
  }

  private async attach(file: File): Promise<void> {
    this.setAttachment({ state: "loading" });
    try {
      const url = await shrinkPhoto(file);
      if (this.attachment?.state === "loading") this.setAttachment({ state: "ready", url });
    } catch {
      if (this.attachment?.state === "loading") this.setAttachment({ state: "error" });
    }
  }

  private async toggleRecording(): Promise<void> {
    if (this.voice === "working") return;
    if (this.voice === "recording") return this.finishRecording();
    this.showVoiceStatus("");
    this.el.recordingTime.textContent = formatDuration(0);
    this.setVoice("recording");
    this.waveform.reset();
    try {
      await this.recorder.start(
        (seconds) => { this.el.recordingTime.textContent = formatDuration(seconds); },
        () => void this.finishRecording(),
      );
      if ((this.voice as Voice) !== "recording") return this.recorder.cancel();   // schon während der Mikrofon-Frage verworfen
      this.animateWaveform();
    } catch (e) {
      this.setVoice("idle");
      this.showVoiceStatus(microphoneError(e), true);
    }
  }

  private async finishRecording(): Promise<void> {
    if (this.voice !== "recording") return;
    this.setVoice("working");
    const recording = await this.recorder.stop();
    try {
      if (!recording || recording.seconds < MIN_SECONDS) {
        throw new ApiError(0, "Zum Sprechen aufs Mikrofon tippen, sprechen und dann nochmal tippen.");
      }
      const { text } = await this.api.transcribe(await blobToDataUrl(recording.blob));
      const draft = this.el.input.value.trim();
      this.el.input.value = draft ? `${draft} ${text}` : text;
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        this.showVoiceStatus(e instanceof ApiError ? e.message : "Die Aufnahme ließ sich nicht verarbeiten.", true);
      }
    }
    this.setVoice("idle");
  }

  private cancelRecording(): void {
    this.recorder.cancel();
    this.setVoice("idle");
  }

  /** Pegel etwa 14-mal pro Sekunde abfragen, solange aufgenommen wird. */
  private animateWaveform(): void {
    let last = 0;
    const frame = (now: number) => {
      if (this.voice !== "recording") return;
      if (now - last >= 70) {
        last = now;
        this.waveform.push(this.recorder.level());
      }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }

  private setVoice(voice: Voice): void {
    this.voice = voice;
    const recording = voice === "recording";
    const { form, micButton, photoButton, input } = this.el;
    form.dataset.voice = voice;
    this.el.recordingBar.hidden = voice === "idle";
    micButton.disabled = voice === "working";
    micButton.setAttribute("aria-pressed", String(recording));
    micButton.setAttribute("aria-label", recording ? "Aufnahme fertig" : "Spracheingabe");
    micButton.title = micButton.getAttribute("aria-label") ?? "";
    photoButton.disabled = voice === "working";
    photoButton.setAttribute("aria-label", recording ? "Aufnahme verwerfen" : "Foto anhängen");
    photoButton.title = photoButton.getAttribute("aria-label") ?? "";
    if (voice === "idle") {
      this.fitInput();
      if (!isTouch()) input.focus();
    }
    this.updateSend();
  }

  private showVoiceStatus(text: string, error = false): void {
    this.el.voiceStatus.hidden = !text;
    this.el.voiceStatus.textContent = text;
    this.el.voiceStatus.classList.toggle("error", error);
  }

  private updateSend(): void {
    this.el.send.disabled = this.attachment?.state === "loading" || this.voice !== "idle";
  }

  private setAttachment(attachment: Attachment): void {
    this.attachment = attachment;
    this.el.attachment.hidden = !attachment;
    this.updateSend();
    render(attachmentTemplate(attachment, () => this.setAttachment(null)), this.el.attachment);
    if (attachment?.state === "ready") this.el.input.focus();
  }

  private async send(): Promise<void> {
    const text = this.el.input.value.trim();
    if (this.voice !== "idle") return;
    if (this.attachment && this.attachment.state !== "ready") return;
    const photo = this.attachment?.url;
    if (!text && !photo) return;
    this.el.input.value = "";
    this.fitInput();
    // Auf dem Handy die Tastatur nach dem Absenden schließen – sonst verdeckt sie die Antwort
    if (isTouch()) this.el.input.blur();
    this.setAttachment(null);
    this.showVoiceStatus("");
    this.el.send.disabled = true;

    const reply: Message = { role: "assistant", text: "", typing: true, tables: tableLayoutFor(text) };
    const tools = new Set<string>();
    let model = "";
    const show = () => this.update({ messages: [...this.state.messages.slice(0, -1), { ...reply }] });
    this.update({ messages: [...this.state.messages, { role: "user", text, photo }, reply] });

    try {
      for await (const ev of this.api.chat(text, photo)) {
        if (ev.type === "notice") {
          const before = this.state.messages.slice(0, -2);
          this.update({ messages: [...before, { role: "assistant", text: ev.text }, ...this.state.messages.slice(-2)] });
          continue;
        }
        if (ev.type === "text") reply.text += ev.text;
        else if (ev.type === "tool") tools.add(TOOL_LABELS[ev.name] ?? ev.name);
        else if (ev.type === "model") model = ev.model.split("/").pop() ?? "";
        else if (ev.type === "reset") { reply.text = ""; tools.clear(); }
        else if (ev.type === "error") Object.assign(reply, { role: "error", text: ev.text });
        show();
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 400) Object.assign(reply, { role: "error", text: e.message });
      else if (!(e instanceof ApiError && e.status === 401)) {
        Object.assign(reply, { role: "error", text: "Verbindung unterbrochen. Bitte nochmal versuchen." });
      }
    }
    Object.assign(reply, {
      typing: false,
      text: reply.text.trim() || "(keine Antwort)",
      meta: [...tools, model].filter(Boolean).join(" · "),
    });
    show();
    this.updateSend();
    if (!isTouch()) this.el.input.focus();
  }

  private fitInput(): void {
    const input = this.el.input;
    input.style.height = "auto";
    if (input.value) input.style.height = `${input.scrollHeight}px`;
  }
}
