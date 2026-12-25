/*
 * Monthly client report: months to choose from, and brand colours made safe to read.
 * An agency can pick any colour, so it is darkened where it has to stand out on white.
 */

export const DEFAULT_BRAND_COLOR = "#075cf3";
const MONTHS_OFFERED = 24;

/** "2026-11" for the newest month with a complete day, then back in time. */
export function reportMonths(now = new Date()): string[] {
  // The server counts days in UTC; on the 1st the new month has no complete day yet.
  let y = now.getUTCFullYear();
  let m = now.getUTCMonth() + (now.getUTCDate() > 1 ? 1 : 0);
  const out: string[] = [];
  while (out.length < MONTHS_OFFERED) {
    if (m === 0) {
      m = 12;
      y--;
    }
    out.push(`${y}-${String(m).padStart(2, "0")}`);
    m--;
  }
  return out;
}

function isRunning(month: string, now = new Date()): boolean {
  return month === `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** The month a report is normally about: the last complete one. */
export function defaultMonth(now = new Date()): string {
  return reportMonths(now).find((m) => !isRunning(m, now))!;
}

export function monthName(month: string, year = true): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-US", { month: "long", ...(year ? { year: "numeric" } : {}) });
}

export function monthOption(month: string): string {
  return `${monthName(month)}${isRunning(month) ? " (so far)" : ""}`;
}

function rgb(hex: string): number[] {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
}

function contrastOnWhite(c: number[]): number {
  const [r, g, b] = c.map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05);
}

/** The colour itself, or the nearest darker shade that shows up on a white page. */
export function markColor(hex: string | null, min = 3): string {
  let c = rgb(hex && /^#[0-9a-f]{6}$/i.test(hex) ? hex : DEFAULT_BRAND_COLOR);
  while (contrastOnWhite(c) < min) c = c.map((v) => Math.floor(v * 0.94));
  return `#${c.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

/** Text as list lines: one per line, without the dashes or bullets people type. */
export function textLines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.replace(/^\s*[-*•]\s+/, "").trim())
    .filter(Boolean);
}

/** Any picture the browser can open (SVG and WebP too), as a PNG that fits a report header. */
export async function logoDataUrl(file: File): Promise<string> {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("This file could not be opened as a picture."));
      img.src = url;
    });
    // An SVG without a size reports 0 in some browsers.
    const w = img.naturalWidth || 600;
    const h = img.naturalHeight || 200;
    // Smaller steps until a detailed picture fits the server's limit.
    for (const box of [[720, 240], [480, 160], [300, 100]]) {
      const scale = Math.min(box[0] / w, box[1] / h, file.type === "image/svg+xml" ? Infinity : 1);
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(w * scale));
      canvas.height = Math.max(1, Math.round(h * scale));
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      const out = canvas.toDataURL("image/png");
      if (out.length * 0.75 < 290_000) return out;
    }
    throw new Error("This picture is too detailed. Try a simpler version of your logo.");
  } finally {
    URL.revokeObjectURL(url);
  }
}
