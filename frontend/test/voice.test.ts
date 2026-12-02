import assert from "node:assert/strict";
import { test } from "node:test";
import { formatDuration, loudness, microphoneError, pickMimeType } from "../src/voice.ts";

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

test("Lautstärke: Stille ist 0, lauter Ton höchstens 1", () => {
  assert.equal(loudness(new Uint8Array(64).fill(128)), 0);
  assert.equal(loudness(new Uint8Array(0)), 0);
  const speech = Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 148 : 108));   // ±20 um die Mitte
  assert.ok(loudness(speech) > 0.5 && loudness(speech) <= 1);
  assert.equal(loudness(Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 255 : 0))), 1);
});
