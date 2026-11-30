// Markup shared by the cinema and the stacked layout of the animation reel.

import Image from "next/image";
import type { CSSProperties } from "react";
import {
  pad2,
  splitTitle,
  storyLine,
  type ActBeat,
  type Palette,
  type ReelCopy,
  type WorldBeat,
} from "./reel-model";

export type PlateData = {
  src: string;
  alt: string;
  caption: string;
  palette: Palette;
  pixelated?: boolean;
  tilt: number;
};

export type OpenPlate = (data: PlateData, from: HTMLElement) => void;

/** A world's colours as CSS custom properties. */
export function paletteStyle(
  p: Palette,
  extra: Record<string, string> = {},
): CSSProperties {
  return {
    "--w-bg": p.bg,
    "--w-ink": p.ink,
    "--w-accent": p.accent,
    "--w-title": p.titleAccent,
    "--w-text-accent": p.textAccent,
    "--w-text": p.textInk,
    ...extra,
  } as CSSProperties;
}

/** Giant title: roman first part in the world's ink, italic second part in its accent. */
export function TitleParts({ title, dot }: { title: string; dot?: string }) {
  const [a, b] = splitTitle(title);
  if (b) {
    return (
      <>
        <span>{a}</span> <em>{b}</em>
      </>
    );
  }
  const k = dot ? a.indexOf("i") : -1;
  if (k < 0) return <span className="mw-solo">{a}</span>;
  // plip's brand quirk: the dot of the i is a coloured ball
  return (
    <>
      <span className="mw-solo" aria-hidden="true">
        {a.slice(0, k)}
        <span className="mw-dot-i" style={{ "--mw-dot": dot } as CSSProperties}>
          ı
        </span>
        {a.slice(k + 1)}
      </span>
      <span className="sr-only">{a}</span>
    </>
  );
}

/** The extra printed on a tilted sheet; it opens full size. */
export function Plate({
  beat,
  copy,
  tilt,
  onOpen,
}: {
  beat: WorldBeat;
  copy: ReelCopy;
  tilt: number;
  onOpen: OpenPlate;
}) {
  const extra = beat.item.extra;
  if (!extra) return null;
  const crop = beat.plate ?? { aspect: "4 / 3", pos: "50% 50%" };
  const style = {
    "--mw-plate-aspect": crop.aspect,
    "--mw-tilt": `${tilt}deg`,
  } as CSSProperties;
  return (
    <button
      type="button"
      className="mw-plate"
      style={style}
      aria-label={`${copy.open}: ${extra.label} · ${beat.item.name}`}
      onClick={(event) => {
        const img = event.currentTarget.querySelector("img");
        onOpen(
          {
            src: extra.href,
            alt: `${extra.label} · ${beat.item.name}`,
            caption: `${beat.item.name} · ${extra.label}`,
            palette: beat.palette,
            pixelated: crop.pixelated,
            tilt,
          },
          img ?? event.currentTarget,
        );
      }}
    >
      <span className="mw-plate__img">
        <Image
          src={extra.href}
          alt=""
          fill
          sizes="(min-width: 1080px) 360px, 88vw"
          unoptimized={crop.pixelated}
          className={crop.pixelated ? "is-pixel" : undefined}
          style={{
            objectFit: "cover",
            objectPosition: crop.pos,
            transform: `scale(${crop.zoom ?? 1})`,
            transformOrigin: crop.pos,
          }}
        />
      </span>
      <span className="mw-plate__cap" aria-hidden="true">
        <span>{extra.label}</span>
        <span>{copy.open} +</span>
      </span>
    </button>
  );
}

/** Copy of a world: number, heading, medium, detail phrase, story line and plate. */
export function WorldCopy({
  beat,
  copy,
  headingVisible,
  tilt,
  onOpen,
}: {
  beat: WorldBeat;
  copy: ReelCopy;
  headingVisible: boolean;
  tilt: number;
  onOpen: OpenPlate;
}) {
  const { item } = beat;
  const story = storyLine(item.label);
  return (
    <>
      <p className="mw-num">
        <b>{pad2(beat.no)}</b>/ {pad2(beat.total)}
        <span>
          {copy.act} {beat.act.num}
        </span>
      </p>
      <h4
        id={`${beat.id}-h`}
        className={headingVisible ? "mw-title" : "mw-title sr-only"}
      >
        <TitleParts title={item.name} dot={beat.dot} />
      </h4>
      <p className="mw-medium">{item.medium}</p>
      <p className="mw-detail">{item.detail}</p>
      {story && <p className="mw-story">{story}</p>}
      <Plate beat={beat} copy={copy} tilt={tilt} onOpen={onOpen} />
    </>
  );
}

/** Act card copy: eyebrow, the act title in the site's two-line pattern and the programme. */
export function ActCopy({ beat, copy }: { beat: ActBeat; copy: ReelCopy }) {
  return (
    <>
      <p className="mw-act-eyebrow">
        {copy.act} {beat.num} · {beat.act.group} · {beat.worlds.length}{" "}
        {copy.pieces}
      </p>
      <h3 className="mw-act-title" id={`${beat.id}-h`}>
        {beat.act.titleTop} <em>{beat.act.titleBottom}</em>
      </h3>
      <ol className="mw-prog">
        {beat.worlds.map((w) => (
          <li
            key={w.id}
            style={{ "--mw-dot": w.palette.accent } as CSSProperties}
          >
            <span className="mw-prog__no">{pad2(w.no)}</span>
            <span className="mw-prog__name">{w.item.name}</span>
            <span className="mw-prog__med">{w.item.medium}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

/** A colour script (the animation-film artefact): one panel per world, in its colours. */
export function ColorScript({
  worlds,
  whole = false,
}: {
  worlds: WorldBeat[];
  whole?: boolean;
}) {
  return (
    <div
      className={whole ? "mw-script mw-script--reel" : "mw-script"}
      aria-hidden="true"
    >
      {worlds.map((w) => (
        <span
          key={w.id}
          style={
            {
              "--s-bg": w.palette.bg,
              "--s-accent": w.palette.accent,
              "--s-ink": w.palette.ink,
            } as CSSProperties
          }
        >
          <i>{pad2(w.no)}</i>
        </span>
      ))}
    </div>
  );
}

export function EndCopy({
  copy,
  total,
  onReplay,
}: {
  copy: ReelCopy;
  total: number;
  onReplay: () => void;
}) {
  return (
    <>
      <p className="mw-act-eyebrow">
        {copy.endEyebrow} · {total} {copy.pieces}
      </p>
      <h3 className="mw-act-title" id="reel-end-h">
        {copy.endTitleTop} <em>{copy.endTitleBottom}</em>
      </h3>
      <p className="mw-end-spec">{copy.spec}</p>
      <p className="mw-end-links">
        <button type="button" className="mw-text-btn" onClick={onReplay}>
          {copy.replay} <span aria-hidden="true">↑</span>
        </button>
      </p>
    </>
  );
}
