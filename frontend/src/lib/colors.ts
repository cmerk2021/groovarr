// Client-side dominant colour extraction for the adaptive background (cached per image URL).

export type Palette = [string, string, string];

const cache = new Map<string, Promise<Palette | null>>();
const STORE_KEY = "groovarr.palettes";

function readStore(): Record<string, Palette> {
  try {
    return JSON.parse(sessionStorage.getItem(STORE_KEY) || "{}") as Record<string, Palette>;
  } catch {
    return {};
  }
}
function writeStore(url: string, p: Palette) {
  try {
    const s = readStore();
    const keys = Object.keys(s);
    if (keys.length > 80) delete s[keys[0]];
    s[url] = p;
    sessionStorage.setItem(STORE_KEY, JSON.stringify(s));
  } catch {
    /* storage unavailable */
  }
}

function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const l = (max + min) / 2;
  const d = max - min;
  if (d === 0) return [0, 0, l];
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

/** Pick up to three vivid, well-separated colours from pixel data. */
export function dominantColors(data: Uint8ClampedArray): Palette | null {
  const buckets = new Map<number, { n: number; r: number; g: number; b: number }>();
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 200) continue;
    const key = ((data[i] >> 5) << 6) | ((data[i + 1] >> 5) << 3) | (data[i + 2] >> 5);
    const b = buckets.get(key) ?? { n: 0, r: 0, g: 0, b: 0 };
    b.n++; b.r += data[i]; b.g += data[i + 1]; b.b += data[i + 2];
    buckets.set(key, b);
  }
  const scored = [...buckets.values()]
    .map((b) => {
      const r = b.r / b.n, g = b.g / b.n, bl = b.b / b.n;
      const [h, s, l] = rgbToHsl(r, g, bl);
      // favour populous, saturated, mid-lightness colours; ignore near-black/white
      const score = b.n * (0.25 + s) * (1 - Math.abs(l - 0.5) * 1.4);
      return { h, s, l, score: l < 0.08 || l > 0.95 ? 0 : score };
    })
    .filter((c) => c.score > 0)
    .sort((a, b) => b.score - a.score);
  if (!scored.length) return null;
  const picked: typeof scored = [];
  for (const c of scored) {
    const dh = (o: (typeof scored)[number]) => Math.min(Math.abs(c.h - o.h), 360 - Math.abs(c.h - o.h));
    if (picked.every((o) => dh(o) > 28)) picked.push(c);
    if (picked.length === 3) break;
  }
  while (picked.length < 3) picked.push({ ...picked[picked.length - 1], h: (picked[picked.length - 1].h + 40) % 360, score: 0 });
  const css = (c: (typeof picked)[number]) =>
    `hsl(${Math.round(c.h)} ${Math.round(Math.max(0.45, Math.min(0.85, c.s)) * 100)}% ${Math.round(Math.max(0.38, Math.min(0.58, c.l)) * 100)}%)`;
  return [css(picked[0]), css(picked[1]), css(picked[2])];
}

export function paletteFor(url: string): Promise<Palette | null> {
  const stored = readStore()[url];
  if (stored) return Promise.resolve(stored);
  let p = cache.get(url);
  if (!p) {
    p = new Promise<Palette | null>((resolve) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.decoding = "async";
      img.onload = () => {
        try {
          const c = document.createElement("canvas");
          c.width = c.height = 32;
          const ctx = c.getContext("2d", { willReadFrequently: true });
          if (!ctx) return resolve(null);
          ctx.drawImage(img, 0, 0, 32, 32);
          const pal = dominantColors(ctx.getImageData(0, 0, 32, 32).data);
          if (pal) writeStore(url, pal);
          resolve(pal);
        } catch {
          resolve(null); // tainted canvas (no CORS): fall back to the page theme colour
        }
      };
      img.onerror = () => resolve(null);
      img.src = url;
    });
    cache.set(url, p);
  }
  return p;
}

/** Page theme colours (hue-based) for non-cover pages. */
export const THEME_COLORS = {
  default: "oklch(0.62 0.12 178)",
  green: "oklch(0.65 0.17 150)",
  amber: "oklch(0.72 0.16 75)",
  blue: "oklch(0.6 0.16 250)",
  violet: "oklch(0.6 0.18 300)",
  red: "oklch(0.6 0.2 25)",
  teal: "oklch(0.65 0.12 190)",
} as const;
export type ThemeColor = keyof typeof THEME_COLORS;

export function themePalette(color: ThemeColor): Palette {
  const base = THEME_COLORS[color];
  return [base, `color-mix(in oklab, ${base} 60%, oklch(0.55 0.15 280))`, `color-mix(in oklab, ${base} 50%, oklch(0.6 0.12 200))`];
}
