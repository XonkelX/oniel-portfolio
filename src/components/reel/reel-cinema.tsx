"use client";

import {
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  type CSSProperties,
} from "react";
import { createCinemaEngine, type CinemaEngine } from "./reel-engine";
import { pad2, type ReelCopy, type ReelModel } from "./reel-model";
import {
  ActCopy,
  ColorScript,
  EndCopy,
  TitleParts,
  WorldCopy,
  paletteStyle,
  type OpenPlate,
} from "./reel-parts";

type State = { active: number; paused: boolean };
type Action = { type: "activate"; index: number } | { type: "togglePause" };

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "activate":
      return state.active === action.index
        ? state
        : { ...state, active: action.index };
    case "togglePause":
      return { ...state, paused: !state.paused };
  }
}

/**
 * Desktop "cinema": a sticky stage the height of the window holds every world. The copy of
 * each piece scrolls past in the left rail; when it has risen above the title band its world
 * becomes active and the whole stage changes to it with that world's own transition.
 */
export function ReelCinema({
  model,
  copy,
  onOpenPlate,
}: {
  model: ReelModel;
  copy: ReelCopy;
  onOpenPlate: OpenPlate;
}) {
  const [state, dispatch] = useReducer(reducer, { active: 0, paused: false });
  const rootRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const shakeRef = useRef<HTMLDivElement>(null);
  const guideRef = useRef<HTMLDivElement>(null);
  const tcRef = useRef<HTMLSpanElement>(null);
  const sceneRefs = useRef<(HTMLDivElement | null)[]>([]);
  const videoRefs = useRef<(HTMLVideoElement | null)[]>([]);
  const beatRefs = useRef<(HTMLElement | null)[]>([]);
  const leadRefs = useRef<(HTMLDivElement | null)[]>([]);
  const engineRef = useRef<CinemaEngine | null>(null);

  useLayoutEffect(() => {
    const root = rootRef.current;
    const track = trackRef.current;
    const stage = stageRef.current;
    const shake = shakeRef.current;
    const guide = guideRef.current;
    const tc = tcRef.current;
    const scenes = model.beats.map((beat) => sceneRefs.current[beat.i]);
    const beats = model.beats.map((beat) => beatRefs.current[beat.i]);
    const leads = leadRefs.current.slice(0, 3);
    if (
      !root ||
      !track ||
      !stage ||
      !shake ||
      !guide ||
      !tc ||
      scenes.some((node) => !node) ||
      beats.some((node) => !node) ||
      leads.some((node) => !node)
    ) {
      return;
    }
    const engine = createCinemaEngine(
      {
        root,
        track,
        stage,
        shake,
        guide,
        tc,
        scenes: scenes as HTMLElement[],
        videos: model.beats.map((beat) => videoRefs.current[beat.i] ?? null),
        beats: beats as HTMLElement[],
        leads: leads as HTMLElement[],
      },
      model.beats,
      (index) => dispatch({ type: "activate", index }),
    );
    engineRef.current = engine;
    return () => {
      engine.destroy();
      engineRef.current = null;
    };
  }, [model]);

  useEffect(() => {
    engineRef.current?.setPaused(state.paused);
  }, [state.paused]);

  const jump = (index: number) => engineRef.current?.jumpTo(index, true);
  const togglePause = () => dispatch({ type: "togglePause" });

  return (
    <div
      ref={rootRef}
      className={state.paused ? "mw-cin is-paused" : "mw-cin"}
      data-kind="act"
    >
      <div ref={trackRef} className="mw-track">
        <div ref={stageRef} className="mw-stage">
          <div ref={shakeRef} className="mw-shake">
            {model.beats.map((beat) => (
              <div
                key={beat.id}
                ref={(node) => {
                  sceneRefs.current[beat.i] = node;
                }}
                className={`mw-scene mw-scene--${beat.kind}`}
                style={paletteStyle(beat.palette)}
              >
                {beat.kind === "world" && (
                  <>
                    <div className="mw-screen" onClick={togglePause}>
                      <div
                        className="mw-screen__media"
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
                        />
                      </div>
                    </div>
                    <p className="mw-band-title" aria-hidden="true">
                      <TitleParts title={beat.item.name} dot={beat.dot} />
                    </p>
                  </>
                )}
                {beat.kind === "act" && (
                  <>
                    <ColorScript worlds={beat.worlds} />
                    <p className="mw-act-num" aria-hidden="true">
                      {beat.num}
                    </p>
                  </>
                )}
                {beat.kind === "end" && (
                  <ColorScript worlds={model.worlds} whole />
                )}
              </div>
            ))}
            {[0, 1, 2].map((k) => (
              <div
                key={k}
                ref={(node) => {
                  leadRefs.current[k] = node;
                }}
                className="mw-lead"
                hidden
              />
            ))}
            <div ref={guideRef} className="mw-guide" aria-hidden="true" />
          </div>
        </div>

        <div
          className="mw-beats"
          onFocus={(event) => {
            const node = (event.target as HTMLElement).closest<HTMLElement>(
              ".mw-beat",
            );
            if (!node || node === event.target) return;
            engineRef.current?.focusBeat(Number(node.dataset.i));
          }}
        >
          <div className="mw-hud">
            <nav className="mw-index" aria-label={copy.indexLabel}>
              <ol className="mw-idx">
                {model.acts.map((act) => {
                  const open =
                    state.active >= act.i &&
                    state.active <= act.i + act.worlds.length;
                  return (
                    <li
                      key={act.id}
                      className={
                        open ? "mw-idx__group is-open" : "mw-idx__group"
                      }
                    >
                      <a
                        className="mw-idx__act"
                        href={`#${act.id}`}
                        aria-label={`${copy.act} ${act.num}: ${act.act.group}`}
                        aria-current={
                          state.active === act.i ? "true" : undefined
                        }
                        onClick={(event) => {
                          event.preventDefault();
                          jump(act.i);
                        }}
                      >
                        {act.act.group}
                      </a>
                      <ol className="mw-idx__worlds">
                        {act.worlds.map((world) => (
                          <li key={world.id}>
                            <a
                              className="mw-idx__world"
                              href={`#${world.id}`}
                              aria-label={`${pad2(world.no)}: ${world.item.name}`}
                              aria-current={
                                state.active === world.i ? "true" : undefined
                              }
                              onClick={(event) => {
                                event.preventDefault();
                                jump(world.i);
                              }}
                            >
                              <span className="mw-idx__name" aria-hidden="true">
                                {world.item.name}
                              </span>
                              <span className="mw-idx__no" aria-hidden="true">
                                {pad2(world.no)}
                              </span>
                              <span
                                className="mw-idx__tick"
                                aria-hidden="true"
                              />
                            </a>
                          </li>
                        ))}
                      </ol>
                    </li>
                  );
                })}
              </ol>
            </nav>
            <div className="mw-ctrl">
              <button
                type="button"
                className="mw-btn"
                aria-label={state.paused ? copy.playVideo : copy.pauseVideo}
                onClick={togglePause}
              >
                <span className="mw-btn__ico" aria-hidden="true" />
                <span>{state.paused ? copy.play : copy.pause}</span>
              </button>
              <span ref={tcRef} className="mw-tc" aria-hidden="true">
                TC 00:00:00:00
              </span>
            </div>
          </div>

          {model.beats.map((beat) => {
            const Tag = beat.kind === "world" ? "article" : "section";
            const extra = beat.kind === "world" && beat.item.extra;
            const className = [
              "mw-beat",
              `mw-beat--${beat.kind}`,
              extra ? "has-extra" : "",
              state.active === beat.i ? "is-active" : "",
            ]
              .filter(Boolean)
              .join(" ");
            return (
              <Tag
                key={beat.id}
                ref={(node: HTMLElement | null) => {
                  beatRefs.current[beat.i] = node;
                }}
                id={beat.id}
                className={className}
                data-i={beat.i}
                tabIndex={-1}
                aria-labelledby={`${beat.id}-h`}
                style={paletteStyle(beat.palette)}
              >
                <div className={`mw-copy mw-copy--${beat.kind}`}>
                  {beat.kind === "act" && <ActCopy beat={beat} copy={copy} />}
                  {beat.kind === "world" && (
                    <WorldCopy
                      beat={beat}
                      copy={copy}
                      headingVisible={false}
                      tilt={-5}
                      onOpen={onOpenPlate}
                    />
                  )}
                  {beat.kind === "end" && (
                    <EndCopy
                      copy={copy}
                      total={model.worlds.length}
                      onReplay={() => jump(0)}
                    />
                  )}
                </div>
              </Tag>
            );
          })}
        </div>
      </div>
    </div>
  );
}
