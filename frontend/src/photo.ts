// Fotos für den Chat: im Browser verkleinern und als JPEG neu zeichnen. Das spart Datenvolumen,
// macht aus iPhone-HEIC ein Format, das jedes Modell liest, und entfernt dabei Standort & Co. (EXIF).

export const MAX_SIDE = 1600;   // reicht, um Katalogtext gut zu lesen
const QUALITY = 0.85;

/** Neue Größe, die in MAX_SIDE × MAX_SIDE passt – Seitenverhältnis bleibt, nie vergrößern. */
export function fitWithin(width: number, height: number, max = MAX_SIDE): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/** Liest ein Foto (auch HEIC auf dem iPhone) und liefert ein verkleinertes JPEG als data:-URL. */
export async function shrinkPhoto(file: File): Promise<string> {
  const image = await decode(file);
  try {
    const size = fitWithin(image.width, image.height);
    const canvas = document.createElement("canvas");
    Object.assign(canvas, size);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Kein Canvas");
    ctx.fillStyle = "#fff";                         // transparente PNGs nicht schwarz werden lassen
    ctx.fillRect(0, 0, size.width, size.height);
    ctx.drawImage(image, 0, 0, size.width, size.height);
    return canvas.toDataURL("image/jpeg", QUALITY);
  } finally {
    if ("close" in image) image.close();
  }
}

async function decode(file: File): Promise<ImageBitmap | HTMLImageElement> {
  try {
    // dreht das Foto gleich richtig herum (Handy hochkant)
    return await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    // ältere Safari-Versionen: über ein <img> laden
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      return img;
    } finally {
      URL.revokeObjectURL(url);
    }
  }
}
