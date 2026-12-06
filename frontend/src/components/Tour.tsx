"use client";

/**
 * The guided product tour. Each step highlights one part of the app (found by
 * its data-tour attribute) with a spotlight and explains it in a small card.
 * Steps whose target isn't on screen (for example the sidebar on a phone) show
 * as a centred card instead, so the tour works at every screen size.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { placeCard, Rect, TOUR_STEPS } from "@/lib/tour";
import { Button, buttonClass, cx } from "@/components/ui";

const PAD = 6; // spotlight padding around the target

function findTarget(target?: string): HTMLElement | null {
  if (!target) return null;
  const candidates = Array.from(document.querySelectorAll<HTMLElement>(`[data-tour="${target}"]`));
  // the visible one (the desktop sidebar is display:none on small screens)
  return candidates.find((el) => el.getClientRects().length > 0) ?? null;
}

function toRect(el: HTMLElement): Rect {
  const r = el.getBoundingClientRect();
  return { top: r.top - PAD, left: r.left - PAD, width: r.width + PAD * 2, height: r.height + PAD * 2 };
}

export default function Tour({ onClose }: { onClose: (completed: boolean) => void }) {
  const router = useRouter();
  const [index, setIndex] = useState(0);
  const [rect, setRect] = useState<Rect | null>(null);
  const [cardPos, setCardPos] = useState<{ top: number; left: number } | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const primary = useRef<HTMLButtonElement>(null);

  const step = TOUR_STEPS[index];
  const last = index === TOUR_STEPS.length - 1;

  const measure = useCallback(() => {
    const el = findTarget(step.target);
    const next = el ? toRect(el) : null;
    setRect(next);
    if (card.current) {
      const size = { width: card.current.offsetWidth, height: card.current.offsetHeight };
      const pos = placeCard(next, size, { width: window.innerWidth, height: window.innerHeight });
      setCardPos({ top: pos.top, left: pos.left });
    }
  }, [step.target]);

  // bring the target into view, then measure
  useLayoutEffect(() => {
    const el = findTarget(step.target);
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
    measure();
  }, [measure, step.target]);

  useEffect(() => {
    primary.current?.focus();
  }, [index]);

  useEffect(() => {
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [measure]);

  const next = useCallback(() => {
    if (last) onClose(true);
    else setIndex((i) => i + 1);
  }, [last, onClose]);
  const back = useCallback(() => setIndex((i) => Math.max(0, i - 1)), []);

  // keys: → / Enter next, ← back, Esc skip. Captured so page shortcuts don't also fire.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose(false);
      else if (e.key === "ArrowRight") next();
      else if (e.key === "ArrowLeft") back();
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [next, back, onClose]);

  return (
    <div className="fixed inset-0 z-[60]" data-testid="kf-tour">
      {/* blocks clicks on the page while the tour is open */}
      <div className={cx("absolute inset-0", !rect && "bg-[rgb(2_6_23/0.55)]")} aria-hidden />
      {rect && (
        <div
          aria-hidden
          className="pointer-events-none absolute rounded-xl ring-2 ring-brand-500 transition-all duration-200"
          style={{
            top: rect.top,
            left: rect.left,
            width: rect.width,
            height: rect.height,
            boxShadow: "0 0 0 9999px rgb(2 6 23 / 0.55)",
          }}
        />
      )}

      <div
        ref={card}
        role="dialog"
        aria-modal="true"
        aria-labelledby="kf-tour-title"
        aria-describedby="kf-tour-body"
        style={{ top: cardPos?.top ?? -9999, left: cardPos?.left ?? -9999 }}
        className="absolute w-[min(340px,calc(100vw-24px))] rounded-xl border border-slate-200 bg-white p-5 shadow-2xl"
      >
        <p className="text-[11px] font-semibold uppercase tracking-wider text-brand-600">
          Step {index + 1} of {TOUR_STEPS.length}
        </p>
        <h2 id="kf-tour-title" className="mt-1 text-base font-semibold text-slate-900">
          {step.title}
        </h2>
        <p id="kf-tour-body" className="mt-1.5 text-sm leading-6 text-slate-600">
          {step.body}
        </p>

        <div className="mt-4 flex items-center gap-1" aria-hidden>
          {TOUR_STEPS.map((s, i) => (
            <span
              key={s.id}
              className={cx("h-1.5 rounded-full transition-all", i === index ? "w-5 bg-brand-600" : "w-1.5 bg-slate-200")}
            />
          ))}
        </div>

        <div className="mt-4 flex items-center justify-between gap-2">
          {last ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                onClose(true);
                router.push("/upload");
              }}
            >
              Upload a document
            </Button>
          ) : (
            <Button variant="ghost" size="sm" onClick={() => onClose(false)}>
              Skip tour
            </Button>
          )}
          <div className="flex items-center gap-2">
            {index > 0 && (
              <Button variant="secondary" size="sm" onClick={back}>
                Back
              </Button>
            )}
            <button ref={primary} type="button" className={buttonClass("primary", "sm")} onClick={next}>
              {last ? "Finish" : index === 0 ? "Start the tour" : "Next"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
