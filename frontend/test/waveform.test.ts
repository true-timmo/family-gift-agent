import assert from "node:assert/strict";
import { test } from "node:test";
import { barCount, barHeight } from "../src/waveform.ts";

test("so viele Balken, wie in die Breite passen", () => {
  assert.equal(barCount(100), 20);
  assert.equal(barCount(0), 1);
});

test("Balkenhöhe wächst mit der Lautstärke, bleibt aber sichtbar und im Rahmen", () => {
  assert.equal(barHeight(0, 30), 2);
  assert.equal(barHeight(0.5, 30), 15);
  assert.equal(barHeight(3, 30), 30);
});
