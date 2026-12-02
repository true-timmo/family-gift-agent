import assert from "node:assert/strict";
import { test } from "node:test";
import { fitWithin, MAX_SIDE } from "../src/photo.ts";

test("große Fotos werden auf die lange Seite verkleinert", () => {
  assert.deepEqual(fitWithin(4032, 3024), { width: MAX_SIDE, height: 1200 });
  assert.deepEqual(fitWithin(3024, 4032), { width: 1200, height: MAX_SIDE });
});

test("kleine Fotos bleiben, wie sie sind", () => {
  assert.deepEqual(fitWithin(800, 600), { width: 800, height: 600 });
});
