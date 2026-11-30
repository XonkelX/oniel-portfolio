"use client";

import { useEffect, useRef, useState } from "react";
import type { homeCopy } from "@/content/home";
import { useReducedMotion } from "@/components/use-reduced-motion";
import "./game-ui-showcase.css";

type GameUiCopy = ReturnType<typeof homeCopy>["gameUi"];

const BASE = "/ui/hachure";

/** The Hachure game UI kit: a walkthrough loop, what the kit contains, the live prototype and its screens. */
export function GameUiShowcase({ copy }: { copy: GameUiCopy }) {
  const video = useRef<HTMLVideoElement>(null);
  const reduceMotion = useReducedMotion();
  // The visitor's own choice; without one the loop follows the reduced-motion preference.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const [visible, setVisible] = useState(false);
  const paused = chosen ?? reduceMotion;

  useEffect(() => {
    const node = video.current;
    if (!node) return;
    // React does not render the muted attribute on the server, so set it before any play().
    node.muted = true;
    const observer = new IntersectionObserver(
      ([entry]) => setVisible(entry.isIntersecting),
      { threshold: 0.35 },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const node = video.current;
    if (!node) return;
    if (visible && !paused) {
      node.play().catch(() => {});
    } else {
      node.pause();
    }
  }, [visible, paused]);

  function toggle() {
    setChosen(!paused);
  }

  return (
    <section
      className="vino-gameui"
      id={copy.id}
      aria-labelledby="vino-gameui-title"
    >
      <div className="vino-wrap">
        <div className="vino-gameui__head">
          <div>
            <p className="vino-gameui__eyebrow">{copy.eyebrow}</p>
            <h2 id="vino-gameui-title">
              {copy.titleTop} <em>{copy.titleBottom}</em>
            </h2>
          </div>
          <div className="vino-gameui__side">
            <p>{copy.intro}</p>
            <ul className="vino-gameui__chips">
              {copy.chips.map((chip) => (
                <li key={chip}>{chip}</li>
              ))}
            </ul>
          </div>
        </div>

        <div className="vino-gameui__layout">
          <figure className="vino-gameui__player" data-paused={paused}>
            <video
              ref={video}
              src={`${BASE}/hachure.mp4`}
              poster={`${BASE}/hachure.jpg`}
              muted
              loop
              playsInline
              preload="metadata"
              aria-label={copy.label}
              onClick={toggle}
            />
            <button
              className="vino-gameui__toggle"
              type="button"
              aria-pressed={!paused}
              aria-label={`${paused ? copy.play : copy.pause}: ${copy.name}`}
              onClick={toggle}
            >
              {paused ? copy.play : copy.pause}
            </button>
          </figure>

          <div className="vino-gameui__card">
            <p className="vino-gameui__name">{copy.name}</p>
            <p className="vino-gameui__tagline">{copy.tagline}</p>
            <ul className="vino-gameui__contents">
              {copy.contents.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            <div className="vino-gameui__actions">
              <a
                className="vino-gameui__cta"
                href={`${BASE}/index.html`}
                target="_blank"
                rel="noreferrer"
              >
                {copy.prototype} <span aria-hidden="true">↗</span>
              </a>
              <small>{copy.prototypeNote}</small>
              <a
                className="vino-gameui__link"
                href={`${BASE}/components.webp`}
                target="_blank"
                rel="noreferrer"
              >
                {copy.components} <span aria-hidden="true">↗</span>
              </a>
            </div>
          </div>
        </div>

        <ul className="vino-gameui__screens" aria-label={copy.screensLabel}>
          {copy.screens.map((screen) => (
            <li key={screen.id}>
              <a
                href={`${BASE}/${screen.id}.webp`}
                target="_blank"
                rel="noreferrer"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={`${BASE}/thumb-${screen.id}.webp`}
                  alt=""
                  width={640}
                  height={360}
                  loading="lazy"
                  decoding="async"
                />
                <span>{screen.name}</span>
              </a>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
