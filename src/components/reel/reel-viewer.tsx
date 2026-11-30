"use client";

import { useEffect, useRef, type CSSProperties, type RefObject } from "react";
import type { PlateData } from "./reel-parts";

function flip(from: DOMRect, to: DOMRect, rotate: number) {
  return `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height}) rotate(${rotate}deg)`;
}

/**
 * Opens an extra (model sheet, sprites, breakdown) full size. The image grows out of the
 * tilted plate that was clicked and straightens up, on the colour of its world. Native
 * <dialog>: focus is trapped, Esc closes and focus returns to the plate.
 */
export function PlateViewer({
  plate,
  fromRef,
  reduce,
  closeLabel,
  onClosed,
}: {
  plate: PlateData | null;
  fromRef: RefObject<HTMLElement | null>;
  reduce: boolean;
  closeLabel: string;
  onClosed: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const closing = useRef(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    const img = imgRef.current;
    if (!plate || !dialog || !img) return;
    let cancelled = false;
    closing.current = false;
    img
      .decode()
      .catch(() => {})
      .then(() => {
        if (cancelled) return;
        if (!dialog.open) dialog.showModal();
        const from = fromRef.current;
        if (reduce || !from) return;
        const a = from.getBoundingClientRect();
        const b = img.getBoundingClientRect();
        if (!a.width || !b.width) return;
        img.animate(
          [
            { transformOrigin: "0 0", transform: flip(a, b, plate.tilt) },
            { transformOrigin: "0 0", transform: "none" },
          ],
          { duration: 560, easing: "cubic-bezier(0.16, 1, 0.3, 1)" },
        );
        dialog.animate([{ backgroundColor: "transparent" }, {}], {
          duration: 360,
          easing: "ease-out",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [plate, fromRef, reduce]);

  async function close() {
    const dialog = dialogRef.current;
    const img = imgRef.current;
    if (!dialog?.open || closing.current) return;
    closing.current = true;
    const from = fromRef.current;
    if (!reduce && from?.isConnected && img) {
      const a = from.getBoundingClientRect();
      const b = img.getBoundingClientRect();
      if (a.width && b.width && a.bottom > 0 && a.top < window.innerHeight) {
        const shrink = img.animate(
          [
            { transformOrigin: "0 0", transform: "none" },
            {
              transformOrigin: "0 0",
              transform: flip(a, b, plate?.tilt ?? -5),
            },
          ],
          { duration: 380, easing: "cubic-bezier(0.7, 0, 0.84, 0)" },
        );
        dialog.animate([{}, { backgroundColor: "transparent" }], {
          duration: 380,
          easing: "ease-in",
        });
        await shrink.finished.catch(() => {});
      }
    }
    dialog.close();
  }

  const style = plate
    ? ({
        "--v-bg": plate.palette.bg,
        "--v-ink": plate.palette.textInk,
        "--v-accent": plate.palette.textAccent,
      } as CSSProperties)
    : undefined;

  return (
    <dialog
      ref={dialogRef}
      className="mw-viewer"
      aria-labelledby="mw-viewer-title"
      style={style}
      onCancel={(event) => {
        event.preventDefault();
        void close();
      }}
      onClose={onClosed}
      onClick={(event) => {
        const target = event.target as HTMLElement;
        if (
          target === event.currentTarget ||
          target.classList.contains("mw-viewer__stage")
        ) {
          void close();
        }
      }}
    >
      <div className="mw-viewer__stage">
        {plate && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            ref={imgRef}
            className={
              plate.pixelated ? "mw-viewer__img is-pixel" : "mw-viewer__img"
            }
            src={plate.src}
            alt={plate.alt}
            decoding="async"
          />
        )}
      </div>
      <div className="mw-viewer__bar">
        <p id="mw-viewer-title" className="mw-viewer__title">
          {plate?.caption}
        </p>
        <button
          type="button"
          className="mw-viewer__close"
          onClick={() => void close()}
        >
          {closeLabel} <kbd>Esc</kbd>
        </button>
      </div>
    </dialog>
  );
}
