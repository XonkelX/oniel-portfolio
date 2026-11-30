"use client";

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { leadColors, play, type Run } from "./transitions";
import {
  pad2,
  type Beat,
  type ReelCopy,
  type ReelModel,
  type WorldBeat,
} from "./reel-model";
import {
  ActCopy,
  ColorScript,
  EndCopy,
  WorldCopy,
  paletteStyle,
  type OpenPlate,
} from "./reel-parts";

/** Plays a world's own transition the first time it scrolls in, over the world before it. */
function reveal(node: HTMLElement, beat: WorldBeat): Run | null {
  const layer = node.querySelector<HTMLElement>(".mw-sw__layer");
  const media = node.querySelector<HTMLElement>(".mw-sw__media");
  const leads = Array.from(
    node.querySelectorAll<HTMLElement>(":scope > .mw-lead"),
  );
  if (!layer || !media) return null;
  const r = node.getBoundingClientRect();
  const m = media.getBoundingClientRect();
  const screen = {
    x: m.left - r.left,
    y: m.top - r.top,
    w: m.width,
    h: m.height,
  };
  const colors = leadColors(beat.fx, beat.palette, beat.cfg);
  leads.forEach((lead, k) => {
    lead.hidden = k >= colors.length;
    if (k < colors.length) lead.style.background = colors[k];
  });
  node.classList.remove("is-pending");
  const run = play(beat.fx, {
    top: layer,
    bottom: node,
    leads,
    shake: node,
    W: r.width,
    H: r.height,
    screen,
    cfg: beat.cfg,
    point: ([fx, fy]) => [screen.x + fx * screen.w, screen.y + fy * screen.h],
    memo: {},
  });
  void run.promise.then(() => {
    layer.style.clipPath = "";
    layer.style.transform = "";
    node.style.transform = "";
    for (const lead of leads) {
      lead.removeAttribute("style");
      lead.hidden = true;
    }
  });
  return run;
}

/**
 * Phones, tablets and reduced motion: every world is a full-bleed section in its palette,
 * video edge to edge, then the giant title and the copy. Rendered on the server as plain,
 * complete content; with motion allowed, the client then adds the entrances and autoplay.
 */
export function ReelStack({
  model,
  copy,
  motion,
  onOpenPlate,
}: {
  model: ReelModel;
  copy: ReelCopy;
  motion: boolean;
  onOpenPlate: OpenPlate;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const beatRefs = useRef<(HTMLElement | null)[]>([]);
  const mediaRefs = useRef<(HTMLDivElement | null)[]>([]);
  const videoRefs = useRef<(HTMLVideoElement | null)[]>([]);
  const userPaused = useRef(new Set<number>());
  const [playing, setPlaying] = useState<Record<number, boolean>>({});
  const [started, setStarted] = useState<Record<number, boolean>>({});
  const [here, setHere] = useState(0);
  const [pillVisible, setPillVisible] = useState(false);

  // Entrances: worlds still below the fold wait hidden and play their transition on arrival.
  useEffect(() => {
    if (!motion) return;
    const pending = new Map<Element, WorldBeat>();
    const runs: Run[] = [];
    for (const beat of model.worlds) {
      const node = beatRefs.current[beat.i];
      if (
        node &&
        node.getBoundingClientRect().top > window.innerHeight * 0.92
      ) {
        node.classList.add("is-pending");
        pending.set(node, beat);
      }
    }
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const beat = pending.get(entry.target);
          if (!entry.isIntersecting || !beat) continue;
          pending.delete(entry.target);
          io.unobserve(entry.target);
          const run = reveal(entry.target as HTMLElement, beat);
          if (run) runs.push(run);
        }
      },
      { threshold: 0.18 },
    );
    pending.forEach((_, node) => io.observe(node));
    return () => {
      io.disconnect();
      pending.forEach((_, node) => node.classList.remove("is-pending"));
      runs.forEach((run) => run.finish());
    };
  }, [motion, model]);

  // Only what is on screen plays; without motion nothing starts on its own.
  useEffect(() => {
    const paused = userPaused.current;
    const videos = videoRefs.current;
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const i = Number((entry.target as HTMLElement).dataset.i);
          const video = videos[i];
          if (!video) continue;
          const onScreen = entry.intersectionRatio >= 0.55;
          if (motion && onScreen && !paused.has(i)) {
            video.muted = true;
            video.play().catch(() => {});
          } else if (!entry.isIntersecting || (motion && !onScreen)) {
            video.pause();
          }
        }
      },
      { threshold: [0, 0.55] },
    );
    for (const media of mediaRefs.current) if (media) io.observe(media);
    return () => {
      io.disconnect();
      for (const video of videos) video?.pause();
    };
  }, [motion]);

  // Where the reader is (for the floating index) and whether the reel is on screen at all.
  useEffect(() => {
    const spot = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setHere(Number((entry.target as HTMLElement).dataset.i));
          }
        }
      },
      { rootMargin: "-50% 0px -50% 0px" },
    );
    for (const node of beatRefs.current) if (node) spot.observe(node);
    const wrap = wrapRef.current;
    // ignore the band under the sticky header, where the reel's last pixels can linger
    const inView = new IntersectionObserver(
      ([entry]) => setPillVisible(entry.isIntersecting),
      { rootMargin: "-96px 0px -12% 0px" },
    );
    if (wrap) inView.observe(wrap);
    return () => {
      spot.disconnect();
      inView.disconnect();
    };
  }, []);

  function toggle(i: number) {
    const video = videoRefs.current[i];
    if (!video) return;
    if (video.paused) {
      userPaused.current.delete(i);
      video.muted = true;
      video.play().catch(() => {});
    } else {
      userPaused.current.add(i);
      video.pause();
    }
  }

  const spotBeat: Beat = model.beats[here] ?? model.beats[0];
  const spotLabel =
    spotBeat.kind === "world"
      ? `${pad2(spotBeat.no)}/${pad2(spotBeat.total)}`
      : spotBeat.kind === "act"
        ? `${copy.act} ${spotBeat.num}`
        : "";

  return (
    <div
      ref={wrapRef}
      className={motion ? "mw-stack" : "mw-stack is-still"}
      style={
        {
          "--mw-cur-bg": spotBeat.palette.bg,
          "--mw-cur-ink": spotBeat.palette.textInk,
          "--mw-cur-accent": spotBeat.palette.textAccent,
        } as CSSProperties
      }
    >
      {model.beats.map((beat) => {
        const register = (node: HTMLElement | null) => {
          beatRefs.current[beat.i] = node;
        };
        if (beat.kind === "act") {
          return (
            <section
              key={beat.id}
              ref={register}
              id={beat.id}
              className="mw-sa"
              data-i={beat.i}
              aria-labelledby={`${beat.id}-h`}
            >
              <ColorScript worlds={beat.worlds} />
              <div className="mw-sa__copy">
                <ActCopy beat={beat} copy={copy} />
              </div>
              <p className="mw-act-num" aria-hidden="true">
                {beat.num}
              </p>
            </section>
          );
        }
        if (beat.kind === "end") {
          return (
            <section
              key={beat.id}
              ref={register}
              id={beat.id}
              className="mw-sa mw-sa--end"
              data-i={beat.i}
              aria-labelledby="reel-end-h"
            >
              <div className="mw-sa__copy">
                <EndCopy
                  copy={copy}
                  total={model.worlds.length}
                  onReplay={() =>
                    beatRefs.current[0]?.scrollIntoView({
                      behavior: motion ? "smooth" : "auto",
                    })
                  }
                />
              </div>
              <ColorScript worlds={model.worlds} whole />
            </section>
          );
        }
        // the colour of the world before, which this one is revealed over
        const prev = (model.beats[beat.i - 1] ?? beat).palette.bg;
        const isPlaying = playing[beat.i] ?? false;
        const cta = !motion && !started[beat.i];
        return (
          <article
            key={beat.id}
            ref={register}
            id={beat.id}
            className="mw-sw"
            data-i={beat.i}
            aria-labelledby={`${beat.id}-h`}
            style={paletteStyle(beat.palette, { "--w-prev": prev })}
          >
            {[0, 1, 2].map((k) => (
              <div key={k} className="mw-lead" hidden />
            ))}
            <div className="mw-sw__layer">
              <div
                ref={(node) => {
                  mediaRefs.current[beat.i] = node;
                }}
                className="mw-sw__media"
                data-i={beat.i}
                style={
                  {
                    "--w-poster": `url("/reel/${beat.item.id}.jpg")`,
                  } as CSSProperties
                }
              >
                <video
                  ref={(node) => {
                    videoRefs.current[beat.i] = node;
                  }}
                  src={`/reel/${beat.item.id}.mp4`}
                  poster={`/reel/${beat.item.id}.jpg`}
                  muted
                  loop
                  playsInline
                  preload="metadata"
                  aria-label={beat.item.label}
                  onClick={() => toggle(beat.i)}
                  onPlay={() => {
                    setPlaying((p) => ({ ...p, [beat.i]: true }));
                    setStarted((p) => ({ ...p, [beat.i]: true }));
                  }}
                  onPause={() => setPlaying((p) => ({ ...p, [beat.i]: false }))}
                />
                <button
                  type="button"
                  className={cta ? "mw-sw__toggle is-cta" : "mw-sw__toggle"}
                  aria-label={`${isPlaying ? copy.pauseVideo : copy.playVideo}: ${beat.item.name}`}
                  onClick={() => toggle(beat.i)}
                >
                  {isPlaying ? copy.pause : copy.play}
                </button>
              </div>
              <div className="mw-sw__copy">
                <WorldCopy
                  beat={beat}
                  copy={copy}
                  headingVisible
                  tilt={-4}
                  onOpen={onOpenPlate}
                />
              </div>
            </div>
          </article>
        );
      })}

      <button
        type="button"
        className="mw-pill"
        popoverTarget="mw-pieces"
        hidden={!pillVisible}
      >
        <span>{copy.indexButton}</span>
        {spotLabel && <span className="mw-pill__no">{spotLabel}</span>}
      </button>
      <nav
        id="mw-pieces"
        className="mw-pop"
        popover="auto"
        aria-label={copy.indexLabel}
        onClick={(event) => {
          if ((event.target as HTMLElement).closest("a")) {
            event.currentTarget.hidePopover();
          }
        }}
      >
        <ol className="mw-pop__list">
          {model.acts.map((act) => (
            <li key={act.id}>
              <a className="mw-pop__act" href={`#${act.id}`}>
                {copy.act} {act.num} · {act.act.group}
              </a>
              <ol>
                {act.worlds.map((world) => (
                  <li key={world.id}>
                    <a
                      href={`#${world.id}`}
                      style={
                        {
                          "--mw-dot": world.palette.accent,
                          "--mw-dot-bg": world.palette.bg,
                        } as CSSProperties
                      }
                    >
                      <span className="mw-pop__no">{pad2(world.no)}</span>
                      {world.item.name}
                    </a>
                  </li>
                ))}
              </ol>
            </li>
          ))}
        </ol>
      </nav>
    </div>
  );
}
