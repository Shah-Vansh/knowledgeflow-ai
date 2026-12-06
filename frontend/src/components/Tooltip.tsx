"use client";

/**
 * A small accessible tooltip. It shows on hover (after a short delay) and on
 * keyboard focus, hides on leave, blur, click or Esc, and is linked to its
 * trigger with aria-describedby so screen readers announce it. It uses fixed
 * positioning, so scrolling containers (like the sidebar) never clip it.
 */
import {
  cloneElement,
  isValidElement,
  ReactElement,
  ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { cx } from "@/components/ui";

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cx(
        "inline-flex min-w-[1.25rem] items-center justify-center rounded border border-slate-300 bg-slate-50 px-1 py-px font-mono text-[10px] font-medium leading-4 text-slate-600 shadow-[0_1px_0_rgb(15_23_42/0.08)]",
        className
      )}
    >
      {children}
    </kbd>
  );
}

/** Renders a key sequence like ["g", "c"] as  g then c. */
export function KeySequence({ keys, className }: { keys: string[]; className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1", className)}>
      {keys.map((k, i) => (
        <span key={`${k}-${i}`} className="inline-flex items-center gap-1">
          {i > 0 && <span className="text-[10px] text-slate-400">then</span>}
          <Kbd>{k}</Kbd>
        </span>
      ))}
    </span>
  );
}

type Side = "right" | "top" | "bottom";

export default function Tooltip({
  content,
  shortcut,
  side = "right",
  delay = 350,
  className = "inline-flex",
  children,
}: {
  content: ReactNode;
  shortcut?: string[];
  side?: Side;
  delay?: number;
  /** classes for the wrapper around the trigger ("block" for full-width rows) */
  className?: string;
  children: ReactElement;
}) {
  const id = useId();
  const wrapper = useRef<HTMLSpanElement>(null);
  const bubble = useRef<HTMLDivElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  useEffect(() => () => clearTimeout(timer.current), []);

  const show = useCallback(
    (wait: number) => {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setOpen(true), wait);
    },
    []
  );
  const hide = useCallback(() => {
    clearTimeout(timer.current);
    setOpen(false);
    setPos(null);
  }, []);

  useLayoutEffect(() => {
    if (!open || !wrapper.current || !bubble.current) return;
    const t = wrapper.current.getBoundingClientRect();
    const b = bubble.current.getBoundingClientRect();
    const gap = 8;
    let top: number;
    let left: number;
    if (side === "right") {
      top = t.top + t.height / 2 - b.height / 2;
      left = t.right + gap;
      if (left + b.width > window.innerWidth - 8) left = t.left - gap - b.width; // flip left
    } else if (side === "top") {
      top = t.top - gap - b.height;
      left = t.left + t.width / 2 - b.width / 2;
      if (top < 8) top = t.bottom + gap; // flip below
    } else {
      top = t.bottom + gap;
      left = t.left + t.width / 2 - b.width / 2;
      if (top + b.height > window.innerHeight - 8) top = t.top - gap - b.height; // flip above
    }
    top = Math.max(8, Math.min(top, window.innerHeight - b.height - 8));
    left = Math.max(8, Math.min(left, window.innerWidth - b.width - 8));
    setPos({ top, left });
  }, [open, side, content]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && hide();
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", hide, true);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", hide, true);
    };
  }, [open, hide]);

  const trigger = isValidElement(children)
    ? cloneElement(children as ReactElement<{ "aria-describedby"?: string }>, {
        "aria-describedby": open ? id : undefined,
      })
    : children;

  return (
    <span
      ref={wrapper}
      className={className}
      onMouseEnter={() => show(delay)}
      onMouseLeave={hide}
      onFocus={(e) => {
        // keyboard focus only; a mouse click focuses too but shouldn't pop a tooltip
        const target = e.target as HTMLElement;
        let keyboard = true;
        try {
          keyboard = target.matches(":focus-visible");
        } catch {
          // old browsers: always show
        }
        if (keyboard) show(0);
      }}
      onBlur={hide}
      onClick={hide}
    >
      {trigger}
      {open && (
          <div
            ref={bubble}
            id={id}
            role="tooltip"
            style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999 }}
            // slate flips in dark mode, so this is a dark bubble on light pages and a light one on dark pages
            className="pointer-events-none fixed z-[70] max-w-[260px] rounded-lg bg-slate-900 px-3 py-2 text-xs leading-5 text-slate-50 shadow-lg"
          >
            <div>{content}</div>
            {shortcut && (
              <div className="mt-1.5 flex items-center gap-1.5 text-[11px] text-slate-400">
                <span>Shortcut</span>
                <KeySequence keys={shortcut} className="[&_kbd]:border-slate-600 [&_kbd]:bg-slate-800 [&_kbd]:text-slate-100 [&_span]:text-slate-400" />
              </div>
            )}
          </div>
      )}
    </span>
  );
}
