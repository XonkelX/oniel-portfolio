// The imperative half of the cinema: geometry, scroll, scene transitions, playback and the
// timecode. React renders the stage, the copy and the HUD once; this engine only toggles
// classes and writes styles on those nodes, so nothing re-renders while you scroll.

import { leadColors, play, type FxContext, type Run } from "./transitions";
import { timecode, type Beat } from "./reel-model";

export type CinemaParts = {
  root: HTMLElement;
  track: HTMLElement;
  stage: HTMLElement;
  shake: HTMLElement;
  guide: HTMLElement;
  tc: HTMLElement;
  scenes: HTMLElement[];
  videos: (HTMLVideoElement | null)[];
  beats: HTMLElement[];
  leads: HTMLElement[];
};

export type CinemaEngine = {
  setPaused: (paused: boolean) => void;
  jumpTo: (index: number, focus?: boolean) => void;
  /** Tabbing into a copy that is not on stage yet brings its world on stage first. */
  focusBeat: (index: number) => void;
  destroy: () => void;
};

type Geo = {
  W: number;
  H: number;
  /** scroll offset (relative to the track) at which each beat becomes active */
  acts: number[];
};

export function createCinemaEngine(
  parts: CinemaParts,
  model: Beat[],
  onActive: (index: number) => void,
): CinemaEngine {
  const { root, track, stage, shake, guide, tc, scenes, videos, beats, leads } =
    parts;
  const s = {
    active: -1,
    current: 0,
    target: 0,
    incoming: -1,
    run: null as Run | null,
    paused: false,
    inView: false,
    booted: false,
  };
  let geo: Geo | null = null;
  let alive = true;

  for (const video of videos) if (video) video.muted = true;

  /* ---------- geometry ---------- */

  function measure() {
    const header = document.querySelector<HTMLElement>(".site-header");
    const navH = header ? header.getBoundingClientRect().height : 0;
    root.style.setProperty("--mw-nav-h", `${navH}px`);
    const sr = stage.getBoundingClientRect();
    const trackTop = track.getBoundingClientRect().top;
    const bandTop = guide.offsetTop;
    const acts = beats.map((node, i) => {
      const copy = node.firstElementChild as HTMLElement | null;
      const copyH = copy ? copy.offsetHeight : 0;
      const rel = node.getBoundingClientRect().top - trackTop;
      // the copy appears with its bottom on the floor of its region, then scrolls up and out
      const floor = model[i].kind === "world" ? bandTop - 14 : sr.height * 0.86;
      return Math.round(rel - (navH + floor - copyH));
    });
    geo = { W: sr.width, H: sr.height, acts };
    fitTitles(sr.height - bandTop, sr.width);
  }

  /** The giant one-line titles fill the band under the screen. */
  function fitTitles(bandH: number, W: number) {
    for (const scene of scenes) {
      const title = scene.querySelector<HTMLElement>(".mw-band-title");
      if (!title) continue;
      title.style.setProperty("--mw-fs", "100px");
      const avail = W - title.offsetLeft * 2 - window.innerWidth * 0.03;
      const fs = Math.max(
        44,
        Math.min(bandH * 0.94, (avail / title.offsetWidth) * 100),
      );
      title.style.setProperty("--mw-fs", `${fs.toFixed(1)}px`);
    }
  }

  // Before the first activation the stage already shows the first act, so it counts as active.
  function activeFor(y: number) {
    if (!geo) return 0;
    let a = 0;
    for (let i = 1; i < geo.acts.length; i++) if (y >= geo.acts[i]) a = i;
    return a;
  }

  /* ---------- scroll ---------- */

  let ticking = 0;
  function schedule() {
    if (!ticking) ticking = requestAnimationFrame(update);
  }

  function update() {
    ticking = 0;
    if (!geo || !alive) return;
    const y = -track.getBoundingClientRect().top;
    const a = activeFor(y);
    if (!s.booted) {
      s.booted = true;
      s.active = a;
      sceneNow(a);
      onActive(a);
    } else if (a !== s.active) {
      s.active = a;
      onActive(a);
      request(a);
    }
    const start = geo.acts[a];
    const span = (geo.acts[a + 1] ?? start + geo.H) - start;
    const p = Math.min(1, Math.max(0, (y - start) / span));
    scenes[a].style.setProperty("--mw-p", p.toFixed(4));
    const plate = beats[a].querySelector<HTMLElement>(".mw-plate");
    plate?.style.setProperty(
      "--mw-py",
      `${(-(y - start) * 0.14).toFixed(1)}px`,
    );
  }

  /* ---------- stage ---------- */

  function request(i: number) {
    s.target = i;
    if (s.run) {
      s.run.hurry(2.6);
      return;
    }
    if (i !== s.current) transition();
  }

  function context(
    top: HTMLElement,
    bottom: HTMLElement,
    beat: Beat,
  ): FxContext {
    const sr = stage.getBoundingClientRect();
    const scr = (
      top.querySelector(".mw-screen") ?? bottom.querySelector(".mw-screen")
    )?.getBoundingClientRect();
    const screen = scr
      ? {
          x: scr.left - sr.left,
          y: scr.top - sr.top,
          w: scr.width,
          h: scr.height,
        }
      : { x: 0, y: 0, w: sr.width, h: sr.height };
    return {
      top,
      bottom,
      leads,
      shake,
      W: sr.width,
      H: sr.height,
      screen,
      cfg: beat.cfg,
      point: ([fx, fy]) => [screen.x + fx * screen.w, screen.y + fy * screen.h],
      memo: {},
    };
  }

  function resetLayer(node: HTMLElement) {
    node.style.clipPath = "";
    node.style.transform = "";
    const num = node.querySelector<HTMLElement>(".mw-act-num");
    if (num) num.style.transform = "";
  }

  function hideLeads() {
    for (const lead of leads) {
      lead.removeAttribute("style");
      lead.hidden = true;
    }
  }

  function transition() {
    const from = s.current;
    const to = s.target;
    if (from === to || !alive) return;
    const forward = to > from;
    const top = scenes[forward ? to : from];
    const bottom = scenes[forward ? from : to];
    const beat = model[forward ? to : from];

    for (const scene of scenes) scene.classList.remove("is-on", "is-top");
    top.classList.add("is-on", "is-top");
    bottom.classList.add("is-on");
    if (forward) top.style.setProperty("--mw-p", "0");
    const colors = leadColors(beat.fx, beat.palette, beat.cfg);
    leads.forEach((lead, k) => {
      lead.removeAttribute("style");
      lead.hidden = k >= colors.length;
      if (k < colors.length) lead.style.background = colors[k];
    });

    s.incoming = to;
    syncPlayback();
    const run = play(beat.fx, context(top, bottom, beat), {
      reverse: !forward,
    });
    s.run = run;
    const swap = window.setTimeout(() => chrome(model[to]), run.duration * 0.3);
    void run.promise.then(() => {
      window.clearTimeout(swap);
      if (s.run !== run) return; // superseded by sceneNow() or destroy()
      chrome(model[to]);
      resetLayer(top);
      hideLeads();
      shake.style.transform = "";
      for (const scene of scenes) scene.classList.remove("is-on", "is-top");
      scenes[to].classList.add("is-on");
      s.current = to;
      s.run = null;
      s.incoming = -1;
      syncPlayback();
      preloadNext();
      if (s.target !== s.current) requestAnimationFrame(transition);
    });
  }

  function sceneNow(i: number) {
    const running = s.run;
    s.run = null;
    running?.finish();
    s.incoming = -1;
    hideLeads();
    shake.style.transform = "";
    for (const scene of scenes) {
      scene.classList.remove("is-on", "is-top");
      resetLayer(scene);
    }
    scenes[i].classList.add("is-on");
    s.current = s.target = i;
    chrome(model[i]);
    syncPlayback();
    preloadNext();
  }

  /** HUD colours and which controls make sense, switched mid-transition. */
  function chrome(beat: Beat) {
    root.style.setProperty("--mw-cur-bg", beat.palette.bg);
    root.style.setProperty("--mw-cur-ink", beat.palette.textInk);
    root.style.setProperty("--mw-cur-accent", beat.palette.textAccent);
    root.dataset.kind = beat.kind;
  }

  /* ---------- playback ---------- */

  function syncPlayback() {
    videos.forEach((video, i) => {
      if (!video) return;
      const live =
        alive && s.inView && !s.paused && (i === s.current || i === s.incoming);
      if (live) {
        if (video.paused) video.play().catch(() => {});
      } else if (!video.paused) {
        video.pause();
      }
    });
  }

  /** Warm up the clips of the next two worlds so their transitions reveal moving pictures. */
  function preloadNext() {
    for (const k of [1, 2]) {
      const video = videos[s.current + k];
      if (video && video.preload !== "auto") video.preload = "auto";
    }
  }

  let tcFrame = 0;
  let lastText = "";
  function tcLoop() {
    tcFrame = requestAnimationFrame(tcLoop);
    const beat = model[s.current];
    const video = videos[s.current];
    if (!video || beat.kind !== "world") return;
    const text = `TC ${timecode(video.currentTime, beat.fps)} · ${beat.fps} FPS`;
    if (text !== lastText) tc.textContent = lastText = text;
  }

  /* ---------- observers ---------- */

  const io = new IntersectionObserver(
    ([entry]) => {
      s.inView = entry.isIntersecting;
      syncPlayback();
      if (s.inView && !tcFrame) tcLoop();
      if (!s.inView && tcFrame) {
        cancelAnimationFrame(tcFrame);
        tcFrame = 0;
      }
    },
    { threshold: 0 },
  );
  io.observe(track);

  // Stage size (window resizes) and copy heights (fonts, wrapping) both move the activations.
  const ro = new ResizeObserver(() => {
    if (!alive) return;
    measure();
    update();
  });
  ro.observe(stage);
  for (const beat of beats) {
    if (beat.firstElementChild) ro.observe(beat.firstElementChild);
  }

  window.addEventListener("scroll", schedule, { passive: true });
  void document.fonts?.ready.then(() => {
    if (!alive) return;
    measure();
    update();
  });

  measure();
  sceneNow(0);

  /* ---------- navigation ---------- */

  function jumpTo(i: number, focus = true) {
    if (!geo) return;
    const beat = model[i];
    const extra = beat.kind === "world" ? Math.min(96, geo.H * 0.1) : 40;
    const trackTop = track.getBoundingClientRect().top + window.scrollY;
    window.scrollTo({
      top: trackTop + geo.acts[i] + extra,
      behavior: "instant",
    });
    update();
    if (focus) beats[i].focus({ preventScroll: true });
  }

  return {
    setPaused(paused) {
      s.paused = paused;
      syncPlayback();
    },
    jumpTo,
    focusBeat(i) {
      if (i !== s.active) jumpTo(i, false);
    },
    destroy() {
      alive = false;
      window.removeEventListener("scroll", schedule);
      io.disconnect();
      ro.disconnect();
      cancelAnimationFrame(ticking);
      cancelAnimationFrame(tcFrame);
      const running = s.run;
      s.run = null;
      running?.finish();
      hideLeads();
      shake.style.transform = "";
      for (const scene of scenes) {
        scene.classList.remove("is-on", "is-top");
        resetLayer(scene);
      }
      for (const video of videos) video?.pause();
    },
  };
}
