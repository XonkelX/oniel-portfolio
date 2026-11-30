// The reel as a script: act card, its worlds, next act card… and an end card. Texts come from
// the localized `reel` copy; how each world looks and arrives lives here, keyed by piece id.

import type { homeCopy } from "@/content/home";
import type { FxConfig, FxName } from "./transitions";

export type ReelCopy = ReturnType<typeof homeCopy>["reel"];
export type ReelItem = ReelCopy["items"][number];
export type ReelAct = ReelCopy["acts"][number];
type ReelGroup = ReelAct["group"];

/**
 * World colours. `titleAccent` is the italic half of the giant title (large text, 3:1);
 * `textAccent` and `textInk` are for small mono and body text (4.5:1 on `bg`).
 */
export type Palette = {
  bg: string;
  ink: string;
  accent: string;
  titleAccent: string;
  textAccent: string;
  textInk: string;
};

/** How the printed plate crops its extra (model sheet, sprites, breakdown). */
export type PlateCrop = {
  aspect: string;
  pos: string;
  zoom?: number;
  pixelated?: boolean;
};

type WorldStyle = {
  group: ReelGroup;
  fx: FxName;
  /** frame rate of the clip, for the timecode */
  fps: number;
  palette: Palette;
  cfg?: FxConfig;
  plate?: PlateCrop;
  /** plip keeps its brand quirk: a coloured ball over the i */
  dot?: string;
};

const SITE: Palette = {
  bg: "#0a0a0a",
  ink: "#fbfbf8",
  accent: "#3dbe7e",
  titleAccent: "#3dbe7e",
  textAccent: "#3dbe7e",
  textInk: "#fbfbf8",
};

function palette(
  bg: string,
  ink: string,
  accent: string,
  fixes: Partial<Palette> = {},
): Palette {
  return {
    bg,
    ink,
    accent,
    titleAccent: accent,
    textAccent: accent,
    textInk: ink,
    ...fixes,
  };
}

const WORLDS: Record<string, WorldStyle> = {
  dragon: {
    group: "2D",
    fx: "iris",
    fps: 24,
    palette: palette("#1f4f4c", "#f2e6cc", "#e2a83a", {
      textAccent: "#ecb84e",
    }),
    cfg: { origin: [0.7, 0.56] },
    plate: { aspect: "5 / 4", pos: "0% 42%" },
  },
  sulk: {
    group: "2D",
    fx: "bars",
    fps: 30,
    palette: palette("#121212", "#ece8dc", "#d4f53c"),
    plate: { aspect: "4 / 3", pos: "50% 17%" },
  },
  frog: {
    group: "2D",
    fx: "pixels",
    fps: 30,
    palette: palette("#1a1d33", "#e8e4f2", "#f5b83d"),
    plate: { aspect: "4 / 3", pos: "0% 0%", zoom: 2.15, pixelated: true },
  },
  robot: {
    group: "3D",
    fx: "clay",
    fps: 24,
    palette: palette("#3d4650", "#f4efe8", "#d8483a", {
      titleAccent: "#f2b24a",
      textAccent: "#f2b24a",
    }),
  },
  plip: {
    group: "3D",
    fx: "slide",
    fps: 30,
    palette: palette("#e8502a", "#fff6ef", "#2a4fe0", {
      titleAccent: "#fff6ef",
      textAccent: "#13205a",
      textInk: "#1d0d07",
    }),
    cfg: { panels: ["#2a4fe0", "#62d3a4"] },
    dot: "#62d3a4",
  },
  portal: {
    group: "VFX",
    fx: "burst",
    fps: 24,
    palette: palette("#7a2f18", "#fbe7c9", "#3fe0ff"),
    cfg: { origin: [0.53, 0.47] },
    plate: { aspect: "48 / 25", pos: "50% 50%" },
  },
  vfx: {
    group: "VFX",
    fx: "slash",
    fps: 24,
    palette: palette("#e9e4da", "#1b1a19", "#e8434f", {
      titleAccent: "#c42a36",
      textAccent: "#b8222f",
    }),
    plate: { aspect: "4 / 3", pos: "49% 18%", zoom: 1.3 },
  },
  "roblox-emotes": {
    group: "Roblox",
    fx: "splat",
    fps: 30,
    palette: palette("#2b6cb0", "#f3f9ff", "#ff4d3d", {
      titleAccent: "#ffd84a",
      textAccent: "#fff1a8",
    }),
    cfg: { origin: [0.57, 0.4] },
  },
  "roblox-finishers": {
    group: "Roblox",
    fx: "burn",
    fps: 30,
    palette: palette("#0f2a3d", "#e6f6ff", "#ff8a2a"),
    cfg: { flame: "#ffd36b" },
  },
};

type BeatBase = {
  id: string;
  i: number;
  palette: Palette;
  fx: FxName;
  cfg: FxConfig;
};

export type ActBeat = BeatBase & {
  kind: "act";
  num: string;
  act: ReelAct;
  worlds: WorldBeat[];
};

export type WorldBeat = BeatBase & {
  kind: "world";
  no: number;
  total: number;
  item: ReelItem;
  act: ActBeat;
  fps: number;
  plate?: PlateCrop;
  dot?: string;
};

export type EndBeat = BeatBase & { kind: "end" };

export type Beat = ActBeat | WorldBeat | EndBeat;

export type ReelModel = {
  beats: Beat[];
  acts: ActBeat[];
  worlds: WorldBeat[];
};

export const pad2 = (n: number) => String(n).padStart(2, "0");

export function buildReel(copy: ReelCopy): ReelModel {
  const beats: Beat[] = [];
  const acts: ActBeat[] = [];
  const worlds: WorldBeat[] = [];
  const total = copy.items.filter((item) => WORLDS[item.id]).length;
  copy.acts.forEach((act) => {
    const items = copy.items.filter(
      (item) => WORLDS[item.id]?.group === act.group,
    );
    if (!items.length) return;
    const actBeat: ActBeat = {
      kind: "act",
      id: `reel-act-${pad2(acts.length + 1)}`,
      i: beats.length,
      num: pad2(acts.length + 1),
      act,
      palette: SITE,
      fx: "curtain",
      cfg: {},
      worlds: [],
    };
    beats.push(actBeat);
    acts.push(actBeat);
    for (const item of items) {
      const style = WORLDS[item.id];
      const world: WorldBeat = {
        kind: "world",
        id: `reel-${item.id}`,
        i: beats.length,
        no: worlds.length + 1,
        total,
        item,
        act: actBeat,
        palette: style.palette,
        fx: style.fx,
        cfg: style.cfg ?? {},
        fps: style.fps,
        plate: style.plate,
        dot: style.dot,
      };
      actBeat.worlds.push(world);
      worlds.push(world);
      beats.push(world);
    }
  });
  beats.push({
    kind: "end",
    id: "reel-end",
    i: beats.length,
    palette: SITE,
    fx: "curtain",
    cfg: {},
  });
  return { beats, acts, worlds };
}

/** Site pattern for titles: roman first part, italic second part, long titles balanced. */
export function splitTitle(title: string): [string, string] {
  const words = title.trim().split(/\s+/);
  if (words.length === 1) return [words[0], ""];
  if (words.length <= 3) {
    return [words.slice(0, -1).join(" "), words[words.length - 1]];
  }
  let best = 1;
  let bestDiff = Infinity;
  for (let i = 1; i < words.length; i++) {
    const diff = Math.abs(
      words.slice(0, i).join(" ").length - words.slice(i).join(" ").length,
    );
    if (diff <= bestDiff) {
      bestDiff = diff;
      best = i;
    }
  }
  return [words.slice(0, best).join(" "), words.slice(best).join(" ")];
}

/** "2D animation: a small dragon…" -> "A small dragon…." (the story of a piece in one line). */
export function storyLine(label: string) {
  const i = label.indexOf(": ");
  if (i < 0) return "";
  const s = label.slice(i + 2).trim();
  return s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?]$/.test(s) ? "" : ".");
}

/** SMPTE-style timecode HH:MM:SS:FF. */
export function timecode(seconds: number, fps: number) {
  const frames = Math.floor(seconds * fps + 1e-6);
  const s = Math.floor(frames / fps);
  return `${pad2(Math.floor(s / 3600))}:${pad2(Math.floor(s / 60) % 60)}:${pad2(s % 60)}:${pad2(frames % fps)}`;
}
