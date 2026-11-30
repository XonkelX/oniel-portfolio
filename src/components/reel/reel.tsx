"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { useMediaQuery } from "@/components/use-media-query";
import { useReducedMotion } from "@/components/use-reduced-motion";
import { buildReel, type ReelCopy } from "./reel-model";
import type { PlateData } from "./reel-parts";
import { ReelCinema } from "./reel-cinema";
import { ReelStack } from "./reel-stack";
import { PlateViewer } from "./reel-viewer";
import "./reel.css";

// Below ~1080px a 70%-wide screen leaves no room for the copy rail, so tablets get the stack.
const CINEMA_QUERY = "(min-width: 1080px) and (min-height: 560px)";

/**
 * Animation reel ("Mundos"): each piece is a world and the page changes world as you scroll.
 * The server renders the stacked layout (complete, readable content); after hydration,
 * wide screens with motion allowed switch to the cinema.
 */
export function Reel({ copy, skipTo }: { copy: ReelCopy; skipTo: string }) {
  const reduce = useReducedMotion();
  const wide = useMediaQuery(CINEMA_QUERY);
  const model = useMemo(() => buildReel(copy), [copy]);
  const [plate, setPlate] = useState<PlateData | null>(null);
  const fromRef = useRef<HTMLElement | null>(null);
  const openPlate = useCallback((data: PlateData, from: HTMLElement) => {
    fromRef.current = from;
    setPlate(data);
  }, []);
  const closePlate = useCallback(() => setPlate(null), []);

  return (
    <section className="mw" id={copy.id} aria-labelledby="mw-title">
      <div className="vino-wrap mw-head">
        <div>
          <p className="mw-eyebrow">{copy.eyebrow}</p>
          <h2 id="mw-title">
            {copy.titleTop} <em>{copy.titleBottom}</em>
          </h2>
        </div>
        <div className="mw-side">
          <p>{copy.intro}</p>
          <ul className="mw-chips">
            {copy.chips.map((chip) => (
              <li key={chip}>{chip}</li>
            ))}
          </ul>
          <p className="mw-cue">
            <span aria-hidden="true">↓</span> {copy.cue}
          </p>
        </div>
      </div>
      <a className="mw-skip" href={`#${skipTo}`}>
        {copy.skip}
      </a>

      {wide && !reduce ? (
        <ReelCinema model={model} copy={copy} onOpenPlate={openPlate} />
      ) : (
        <ReelStack
          model={model}
          copy={copy}
          motion={!reduce}
          onOpenPlate={openPlate}
        />
      )}

      <PlateViewer
        plate={plate}
        fromRef={fromRef}
        reduce={reduce}
        closeLabel={copy.close}
        onClosed={closePlate}
      />
    </section>
  );
}
