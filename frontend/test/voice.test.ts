import assert from "node:assert/strict";
import { test } from "node:test";
import { formatDuration, microphoneError, pickMimeType } from "../src/voice.ts";

test("Aufnahmeformat: WebM, wenn möglich – sonst MP4 (iPhone)", () => {
  assert.equal(pickMimeType(() => true), "audio/webm;codecs=opus");
  assert.equal(pickMimeType((t) => t === "audio/mp4"), "audio/mp4");
  assert.equal(pickMimeType(() => false), undefined);
});

test("Dauer als Minuten:Sekunden", () => {
  assert.equal(formatDuration(0), "0:00");
  assert.equal(formatDuration(7.9), "0:07");
  assert.equal(formatDuration(75), "1:15");
});

test("verständliche Meldung, wenn das Mikrofon nicht darf", () => {
  assert.match(microphoneError(new DOMException("x", "NotAllowedError")), /erlauben/);
  assert.match(microphoneError(new DOMException("x", "NotFoundError")), /kein Mikrofon/);
  assert.match(microphoneError(new Error("x")), /nicht starten/);
});
