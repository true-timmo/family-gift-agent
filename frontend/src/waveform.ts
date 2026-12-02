// Pegelanzeige während der Aufnahme: Balken laufen von rechts nach links und wachsen mit der Lautstärke.

const BAR = 3;          // Breite eines Balkens (CSS-Pixel)
const GAP = 2;
const MIN_HEIGHT = 2;   // auch Stille zeigt eine feine Punktreihe

/** Wie viele Balken passen in die Breite? */
export function barCount(width: number): number {
  return Math.max(1, Math.floor((width + GAP) / (BAR + GAP)));
}

/** Balkenhöhe für eine Lautstärke 0…1. */
export function barHeight(level: number, maxHeight: number): number {
  return Math.max(MIN_HEIGHT, Math.min(1, level) * maxHeight);
}

export class Waveform {
  private readonly canvas: HTMLCanvasElement;
  private levels: number[] = [];

  constructor(canvas: HTMLCanvasElement) {
    this.canvas = canvas;
  }

  reset(): void {
    this.levels = [];
    this.draw();
  }

  push(level: number): void {
    this.levels.push(level);
    if (this.levels.length > 400) this.levels.splice(0, this.levels.length - 400);
    this.draw();
  }

  private draw(): void {
    const { canvas } = this;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = getComputedStyle(canvas).color;
    const count = barCount(width);
    const shown = this.levels.slice(-count);
    const offset = count - shown.length;      // neue Balken kommen rechts dazu
    for (let i = 0; i < count; i++) {
      const level = i < offset ? 0 : shown[i - offset];
      const h = barHeight(level, height);
      ctx.globalAlpha = i < offset ? 0.35 : 1;
      ctx.beginPath();
      if ("roundRect" in ctx) ctx.roundRect(i * (BAR + GAP), (height - h) / 2, BAR, h, BAR / 2);
      else (ctx as CanvasRenderingContext2D).rect(i * (BAR + GAP), (height - h) / 2, BAR, h);   // Safari 15
      ctx.fill();
    }
  }
}
