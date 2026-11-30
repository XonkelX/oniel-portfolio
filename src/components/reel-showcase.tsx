"use client";

import { useEffect, useRef, useState } from "react";
import type { homeCopy } from "@/content/home";
import { useReducedMotion } from "@/components/use-reduced-motion";
import "./reel-showcase.css";

type ReelCopy = ReturnType<typeof homeCopy>["reel"];

/**
 * Short animation loops (2D, 3D, VFX) in a grid. Each clip plays muted while it is on screen,
 * can be paused, and never autoplays for people who prefer reduced motion.
 */
export function ReelShowcase({ copy }: { copy: ReelCopy }) {
  const videos = useRef<Record<string, HTMLVideoElement | null>>({});
  const reduceMotion = useReducedMotion();
  // Only the visitor's own choices; without one a clip follows the reduced-motion preference.
  const [chosen, setChosen] = useState<Record<string, boolean>>({});
  const [visible, setVisible] = useState<Record<string, boolean>>({});
  const isPaused = (id: string) => chosen[id] ?? reduceMotion;

  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        setVisible((current) => {
          const next = { ...current };
          for (const entry of entries) {
            next[(entry.target as HTMLElement).dataset.id ?? ""] =
              entry.isIntersecting;
          }
          return next;
        });
      },
      { threshold: 0.35 },
    );
    for (const video of Object.values(videos.current)) {
      if (!video) continue;
      // React does not render the muted attribute on the server, so set it before any play().
      video.muted = true;
      observer.observe(video);
    }
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    for (const [id, video] of Object.entries(videos.current)) {
      if (!video) continue;
      if (visible[id] && !(chosen[id] ?? reduceMotion)) {
        video.play().catch(() => {});
      } else {
        video.pause();
      }
    }
  }, [visible, chosen, reduceMotion]);

  function toggle(id: string) {
    setChosen((current) => ({
      ...current,
      [id]: !(current[id] ?? reduceMotion),
    }));
  }

  return (
    <section
      className="vino-reel"
      id={copy.id}
      aria-labelledby="vino-reel-title"
    >
      <div className="vino-wrap">
        <div className="vino-reel__head">
          <div>
            <p className="vino-reel__eyebrow">{copy.eyebrow}</p>
            <h2 id="vino-reel-title">
              {copy.titleTop} <em>{copy.titleBottom}</em>
            </h2>
          </div>
          <div className="vino-reel__side">
            <p>{copy.intro}</p>
            <ul className="vino-reel__chips">
              {copy.chips.map((chip) => (
                <li key={chip}>{chip}</li>
              ))}
            </ul>
          </div>
        </div>

        <ul className="vino-reel__grid">
          {copy.items.map((item) => (
            <li key={item.id}>
              <figure className="vino-clip" data-paused={isPaused(item.id)}>
                <div className="vino-clip__frame">
                  <video
                    ref={(node) => {
                      videos.current[item.id] = node;
                    }}
                    data-id={item.id}
                    src={`/reel/${item.id}.mp4`}
                    poster={`/reel/${item.id}.jpg`}
                    muted
                    loop
                    playsInline
                    preload="metadata"
                    aria-label={item.label}
                    onClick={() => toggle(item.id)}
                  />
                  <button
                    className="vino-clip__toggle"
                    type="button"
                    aria-pressed={!isPaused(item.id)}
                    aria-label={`${isPaused(item.id) ? copy.play : copy.pause}: ${item.name}`}
                    onClick={() => toggle(item.id)}
                  >
                    {isPaused(item.id) ? copy.play : copy.pause}
                  </button>
                </div>
                <figcaption>
                  <small>{item.medium}</small>
                  <b>{item.name}</b>
                  <span>{item.detail}</span>
                  {item.extra && (
                    <a
                      className="vino-clip__extra"
                      href={item.extra.href}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {item.extra.label} <span aria-hidden="true">↗</span>
                    </a>
                  )}
                </figcaption>
              </figure>
            </li>
          ))}
        </ul>
        <p className="vino-reel__spec">{copy.spec}</p>
      </div>
    </section>
  );
}
