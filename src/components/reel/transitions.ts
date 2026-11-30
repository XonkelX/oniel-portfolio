// How one world replaces another in the animation reel. Each effect is a frame function of
// t in [0, 1] that writes clip-path, mask or transform on the incoming layer ("top") and on
// up to three flat colour "leads" that run just ahead of it, so every world arrives with an
// edge in its own colours. Each effect borrows the grammar of its medium: a cartoon iris for
// the mid-century dragon, hard grid bars for the Swiss type spot, an ordered-dither pixel
// dissolve for the pixel art, a lumpy clay wipe on twelve poses per second for the robot…
// Going back (scrolling up) plays the same frames from 1 to 0 on the world being left.

export type FxName =
  | "iris"
  | "bars"
  | "pixels"
  | "clay"
  | "burst"
  | "slide"
  | "slash"
  | "splat"
  | "burn"
  | "curtain";

export type FxConfig = {
  /** where the effect starts, as fractions of the video frame */
  origin?: readonly [number, number];
  /** plip's colour blocks */
  panels?: readonly [string, string];
  /** the flame front of the burn */
  flame?: string;
};

export type FxRect = { x: number; y: number; w: number; h: number };

export type FxContext = {
  top: HTMLElement;
  bottom: HTMLElement;
  leads: HTMLElement[];
  shake: HTMLElement | null;
  W: number;
  H: number;
  screen: FxRect;
  cfg: FxConfig;
  point: (p: readonly [number, number]) => [number, number];
  /** scratch space for effects that precompute frames */
  memo: { masks?: string[] };
};

export type Run = {
  promise: Promise<void>;
  finish: () => void;
  hurry: (speed?: number) => void;
  duration: number;
};

type Effect = {
  duration: number;
  fps?: number;
  setup?: (c: FxContext) => void;
  frame: (t: number, c: FxContext) => void;
  cleanup?: (c: FxContext) => void;
};

type Point = [number, number];

const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));

const ease = {
  inCubic: (t: number) => t * t * t,
  outCubic: (t: number) => 1 - Math.pow(1 - t, 3),
  inOutCubic: (t: number) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2,
  inOutQuart: (t: number) =>
    t < 0.5 ? 8 * t ** 4 : 1 - Math.pow(-2 * t + 2, 4) / 2,
  outQuart: (t: number) => 1 - Math.pow(1 - t, 4),
  inOutQuint: (t: number) =>
    t < 0.5 ? 16 * t ** 5 : 1 - Math.pow(-2 * t + 2, 5) / 2,
  outBack: (t: number, s = 1.4) =>
    1 + (s + 1) * Math.pow(t - 1, 3) + s * Math.pow(t - 1, 2),
};

/** Deterministic random numbers, so a stepped effect "boils" the same way every time. */
function rng(seed: number) {
  let s = seed >>> 0 || 1;
  return () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296;
}

const f1 = (n: number) => n.toFixed(1);
const poly = (pts: Point[]) =>
  `polygon(${pts.map((p) => `${f1(p[0])}px ${f1(p[1])}px`).join(",")})`;
const circle = (r: number, x: number, y: number) =>
  `circle(${f1(Math.max(0, r))}px at ${f1(x)}px ${f1(y)}px)`;
const far = (x: number, y: number, W: number, H: number) =>
  Math.max(
    Math.hypot(x, y),
    Math.hypot(W - x, y),
    Math.hypot(x, H - y),
    Math.hypot(W - x, H - y),
  );

function setMask(node: HTMLElement, value: string) {
  node.style.maskImage = value;
  node.style.setProperty("-webkit-mask-image", value);
}
function clearMask(node: HTMLElement) {
  for (const prop of [
    "mask-image",
    "mask-size",
    "mask-repeat",
    "mask-position",
  ]) {
    node.style.removeProperty(prop);
    node.style.removeProperty(`-webkit-${prop}`);
  }
}

/* ---------------- effects ---------------- */

// Tizón's birthday: a cartoon iris that opens on the cake, ringed in mustard.
const iris: Effect = {
  duration: 1000,
  frame(t, c) {
    const [ox, oy] = c.point(c.cfg.origin ?? [0.5, 0.5]);
    const R = far(ox, oy, c.W, c.H) + 24;
    const e = ease.inOutCubic(t);
    const r = R * e;
    c.top.style.clipPath = t >= 1 ? "none" : circle(r, ox, oy);
    c.leads[0].style.clipPath = circle(r + 10 + 30 * (1 - e), ox, oy);
  },
};

// SULK: hard bars on the type grid, even rows then odd rows, a chartreuse edge first.
const bars: Effect = {
  duration: 780,
  frame(t, c) {
    const n = c.H > 640 ? 8 : 6;
    const bh = c.H / n;
    const W = c.W;
    const shape = (lag: number) => {
      const right: Point[] = [];
      const left: Point[] = [];
      for (let i = 0; i < n; i++) {
        const order = i % 2 ? n / 2 + (i - 1) / 2 : i / 2;
        const p = ease.inOutQuart(clamp((t + lag - order * 0.07) / 0.4));
        const L = i % 2 ? W * (1 - p) : 0;
        const R = i % 2 ? W : W * p;
        right.push([R, i * bh], [R, (i + 1) * bh]);
        left.unshift([L, (i + 1) * bh], [L, i * bh]);
      }
      return poly(right.concat(left));
    };
    c.top.style.clipPath = t >= 1 ? "none" : shape(0);
    c.leads[0].style.clipPath = shape(0.085);
  },
};

// Frog courier: an ordered-dither (Bayer 4×4) pixel dissolve that falls like rain, at 12 fps.
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
const PIXEL_STEPS = 12;
const pixels: Effect = {
  duration: 920,
  fps: 12,
  setup(c) {
    const cols = c.W > 900 ? 24 : 12;
    const cell = Math.ceil(c.W / cols);
    const rows = Math.ceil(c.H / cell);
    const cells: [number, number, number][] = [];
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        cells.push([
          x,
          y,
          0.55 * (BAYER[(y % 4) * 4 + (x % 4)] / 15) +
            0.45 * (y / Math.max(1, rows - 1)),
        ]);
      }
    }
    const masks: string[] = [];
    for (let k = 0; k <= PIXEL_STEPS; k++) {
      let d = "";
      for (const [x, y, v] of cells) {
        if (k === PIXEL_STEPS || v < k / PIXEL_STEPS) d += `M${x} ${y}h1v1h-1z`;
      }
      const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 ${cols} ${rows}' preserveAspectRatio='none' shape-rendering='crispEdges'><path d='${d || "M0 0"}'/></svg>`;
      masks.push(`url("data:image/svg+xml,${encodeURIComponent(svg)}")`);
    }
    c.memo.masks = masks;
    for (const node of [c.top, c.leads[0]]) {
      const size = `${cols * cell}px ${rows * cell}px`;
      node.style.setProperty("mask-size", size);
      node.style.setProperty("-webkit-mask-size", size);
      node.style.setProperty("mask-repeat", "no-repeat");
      node.style.setProperty("-webkit-mask-repeat", "no-repeat");
      node.style.setProperty("mask-position", "0 0");
      node.style.setProperty("-webkit-mask-position", "0 0");
    }
  },
  frame(t, c) {
    const masks = c.memo.masks ?? [];
    const k = Math.round(t * PIXEL_STEPS);
    setMask(c.top, masks[k]);
    setMask(c.leads[0], masks[Math.min(PIXEL_STEPS, k + 1)]);
  },
  cleanup(c) {
    clearMask(c.top);
    clearMask(c.leads[0]);
  },
};

// The last piece: a lumpy clay edge pushed up from the bottom on twelve poses per second.
const clay: Effect = {
  duration: 880,
  fps: 12,
  frame(t, c) {
    const { W, H } = c;
    const A = Math.max(16, H * 0.034);
    const N = 14;
    const r = rng(311 + Math.round(t * 40));
    const base = (H + 4 * A) * (1 - ease.inOutCubic(t)) - 2 * A;
    const edge = (off: number) => {
      const a = r() * 6.283;
      const b = r() * 6.283;
      const pts: Point[] = [];
      for (let i = 0; i <= N; i++) {
        const x = -30 + (W + 60) * (i / N);
        pts.push([
          x,
          base -
            off +
            A *
              (0.65 * Math.sin((x / W) * 6.2 + a) +
                0.35 * Math.sin((x / W) * 13 + b)),
        ]);
      }
      return poly([[-30, H + 80], ...pts, [W + 30, H + 80]]);
    };
    c.top.style.clipPath = t >= 1 ? "none" : edge(0);
    c.leads[0].style.clipPath = edge(A * 1.3);
  },
};

// The summoning: energy charges at the portal as a small crackling star, then bursts open,
// cel-shaded and drawn on twos, white core first, then cyan.
const burst: Effect = {
  duration: 1000,
  fps: 12,
  frame(t, c) {
    const [ox, oy] = c.point(c.cfg.origin ?? [0.5, 0.46]);
    const Rc = far(ox, oy, c.W, c.H);
    const M = 15;
    const r = rng(907 + Math.round(t * 50));
    const rot = r() * 0.5;
    const star = (R: number) => {
      const pts: Point[] = [];
      for (let i = 0; i < M * 2; i++) {
        const a = rot + (i * Math.PI) / M;
        const k = i % 2 ? 0.62 + r() * 0.06 : 0.94 + r() * 0.14;
        pts.push([ox + Math.cos(a) * R * k, oy + Math.sin(a) * R * k]);
      }
      return poly(pts);
    };
    const charge = clamp(t / 0.36);
    const release = clamp((t - 0.36) / 0.64);
    const R0 = Math.min(c.screen.w, c.screen.h) * 0.15;
    const R =
      release > 0
        ? R0 + (Rc / 0.6 - R0) * ease.outQuart(release)
        : R0 * ease.outBack(charge, 2.2) * (0.86 + 0.14 * Math.sin(t * 70));
    c.top.style.clipPath = t >= 1 ? "none" : star(R);
    c.leads[0].style.clipPath = star(R * 1.18 + 34);
    c.leads[1].style.clipPath = star(R * 1.08 + 16);
  },
};

// plip: the colourways slam in as solid blocks with a bouncy overshoot, tomato last.
const slide: Effect = {
  duration: 1000,
  frame(t, c) {
    const x = (s: number) =>
      (1 - ease.outBack(clamp((t - s) / 0.6), 1.3)) * c.W;
    c.leads[0].style.transform = `translate3d(${f1(x(0))}px,0,0)`;
    c.leads[1].style.transform = `translate3d(${f1(x(0.13))}px,0,0)`;
    c.top.style.transform = t >= 1 ? "" : `translate3d(${f1(x(0.26))}px,0,0)`;
  },
};

// Training dummy: a diagonal sword cut with a white-hot edge, then hit-stop and screen shake.
const slash: Effect = {
  duration: 640,
  frame(t, c) {
    const { W, H } = c;
    const cx = W / 2;
    const cy = H / 2;
    const len = Math.hypot(1, 0.58);
    const d: Point = [1 / len, 0.58 / len];
    const l: Point = [-d[1], d[0]];
    const D = (Math.abs(W * d[0]) + Math.abs(H * d[1])) / 2 + 90;
    const ts = clamp(t / 0.58);
    const s = -D + 2 * D * ease.inOutQuint(ts);
    const B = 5000;
    const quad = (off: number) => {
      const S = s + off;
      const x0 = cx + d[0] * S;
      const y0 = cy + d[1] * S;
      return poly([
        [x0 + l[0] * B, y0 + l[1] * B],
        [x0 - l[0] * B, y0 - l[1] * B],
        [x0 - l[0] * B - d[0] * B, y0 - l[1] * B - d[1] * B],
        [x0 + l[0] * B - d[0] * B, y0 + l[1] * B - d[1] * B],
      ]);
    };
    c.top.style.clipPath = ts >= 1 ? "none" : quad(0);
    c.leads[0].style.clipPath = quad(62);
    c.leads[1].style.clipPath = quad(26);
    const u = clamp((t - 0.64) / 0.36);
    const a = u > 0 && u < 1 ? (1 - u) * (1 - u) : 0;
    if (c.shake) {
      c.shake.style.transform = a
        ? `translate3d(${f1(Math.sin(u * 52) * 14 * a)}px, ${f1(Math.cos(u * 37) * 7 * a)}px, 0)`
        : "";
    }
  },
};

// Winter emotes: a snowball flies in on an arc and splats open into the new world.
const splat: Effect = {
  duration: 1000,
  frame(t, c) {
    const { W, H } = c;
    const [tx, ty] = c.point(c.cfg.origin ?? [0.55, 0.45]);
    const N = 48;
    const p1 = clamp(t / 0.38);
    const p2 = clamp((t - 0.38) / 0.62);
    const e1 = 0.6 * ease.inCubic(p1) + 0.4 * p1;
    const sx = -0.08 * W;
    const sy = 1.08 * H;
    const qx = 0.2 * W;
    const qy = 0.04 * H;
    const bx = (1 - e1) * (1 - e1) * sx + 2 * (1 - e1) * e1 * qx + e1 * e1 * tx;
    const by = (1 - e1) * (1 - e1) * sy + 2 * (1 - e1) * e1 * qy + e1 * e1 * ty;
    const ball = Math.min(W, H) * (0.035 + 0.05 * e1);
    const Rc = far(tx, ty, W, H) * 1.28;
    const e2 = ease.outCubic(p2);
    const r = rng(9);
    const ph = [r() * 6.283, r() * 6.283, r() * 6.283];
    const wob = p2 > 0 ? 0.3 * (1 - e2) + 0.05 : 0;
    const blob = (R: number, x: number, y: number) => {
      const pts: Point[] = [];
      for (let i = 0; i < N; i++) {
        const a = (i / N) * Math.PI * 2;
        const k =
          1 +
          wob *
            (0.55 * Math.sin(3 * a + ph[0]) +
              0.3 * Math.sin(5 * a + ph[1]) +
              0.2 * Math.sin(11 * a + ph[2]));
        pts.push([x + Math.cos(a) * R * k, y + Math.sin(a) * R * k]);
      }
      return poly(pts);
    };
    if (p2 <= 0) {
      c.top.style.clipPath = blob(0, bx, by);
      c.leads[0].style.clipPath = blob(ball, bx, by);
    } else {
      const R = ball + (Rc - ball) * e2;
      c.top.style.clipPath =
        t >= 1 ? "none" : blob(Math.max(0, R - ball * 0.9), tx, ty);
      c.leads[0].style.clipPath = blob(R + 10, tx, ty);
    }
  },
};

// Weapon finishers: Ember burns the old world away from the bottom, flame front first.
const burn: Effect = {
  duration: 1060,
  frame(t, c) {
    const { W, H } = c;
    const N = 34;
    const flick = Math.floor(t * 26);
    const r = rng(500 + flick);
    const base = (H + 180) * (1 - ease.inOutCubic(t)) - 60;
    const tongues = Array.from({ length: N + 1 }, () => r());
    const edge = (off: number, amp: number) => {
      const pts: Point[] = [];
      for (let i = 0; i <= N; i++) {
        const x = -20 + ((W + 40) * i) / N;
        pts.push([
          x,
          base -
            off -
            amp * Math.pow(tongues[i], 2.2) -
            6 * Math.sin(i * 1.7 + flick),
        ]);
      }
      return poly([[-20, H + 160], ...pts, [W + 20, H + 160]]);
    };
    c.top.style.clipPath = t >= 1 ? "none" : edge(0, 46);
    c.leads[0].style.clipPath = edge(30, 64);
    c.leads[1].style.clipPath = edge(14, 54);
  },
};

// Act cards and the end card: a black curtain rises with a thin site-green edge.
const curtain: Effect = {
  duration: 860,
  frame(t, c) {
    const e = ease.inOutQuart(t);
    const y = (1 - e) * c.H;
    c.top.style.clipPath = t >= 1 ? "none" : `inset(${f1(y)}px 0 0 0)`;
    c.leads[0].style.clipPath = `inset(${f1(Math.max(0, y - 6 - 40 * Math.sin(Math.PI * e)))}px 0 0 0)`;
    const num = c.top.querySelector<HTMLElement>(".mw-act-num");
    if (num) {
      num.style.transform =
        t >= 1
          ? ""
          : `translate3d(0, ${(18 * (1 - ease.outCubic(t))).toFixed(2)}%, 0)`;
    }
  },
};

const FX: Record<FxName, Effect> = {
  iris,
  bars,
  pixels,
  clay,
  burst,
  slide,
  slash,
  splat,
  burn,
  curtain,
};

/** Flat colours of the leads that run ahead of each effect. */
export function leadColors(
  name: FxName,
  palette: { ink: string; accent: string },
  cfg: FxConfig = {},
): string[] {
  switch (name) {
    case "burst":
      return ["#ffffff", palette.accent];
    case "slide":
      return cfg.panels ? [...cfg.panels] : [palette.accent, palette.ink];
    case "slash":
      return ["#fffdf6", palette.accent];
    case "splat":
      return ["#ffffff"];
    case "burn":
      return [cfg.flame ?? "#ffd36b", palette.accent];
    case "curtain":
      return ["#3dbe7e"];
    default:
      return [palette.accent];
  }
}

/**
 * Plays an effect. Returns { promise, finish(), hurry(speed) }; hurry() speeds it up when the
 * reader scrolls past several worlds at once, so the stage catches up without skipping craft.
 */
export function play(
  name: FxName,
  ctx: FxContext,
  { reverse = false }: { reverse?: boolean } = {},
): Run {
  const fx = FX[name];
  const steps = fx.fps
    ? Math.max(2, Math.round((fx.duration * fx.fps) / 1000))
    : 0;
  let t = 0;
  let last = 0;
  let raf = 0;
  let speed = 1;
  let done = false;
  let resolve: () => void = () => {};
  const promise = new Promise<void>((r) => (resolve = r));
  const apply = () => {
    const q = steps ? Math.min(1, Math.floor(t * steps + 1e-6) / steps) : t;
    fx.frame(reverse ? 1 - q : q, ctx);
  };
  const finish = () => {
    if (done) return;
    done = true;
    cancelAnimationFrame(raf);
    t = 1;
    fx.frame(reverse ? 0 : 1, ctx);
    fx.cleanup?.(ctx);
    resolve();
  };
  const tick = (now: number) => {
    if (done) return;
    if (last) t = Math.min(1, t + ((now - last) / fx.duration) * speed);
    last = now;
    apply();
    if (t >= 1) finish();
    else raf = requestAnimationFrame(tick);
  };
  fx.setup?.(ctx);
  apply();
  raf = requestAnimationFrame(tick);
  return {
    promise,
    finish,
    duration: fx.duration,
    hurry(s = 2.4) {
      speed = Math.max(speed, s);
    },
  };
}
