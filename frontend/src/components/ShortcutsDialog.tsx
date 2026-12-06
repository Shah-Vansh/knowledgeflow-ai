"use client";

import { useEffect, useRef } from "react";
import { GENERAL_SHORTCUTS, GO_SHORTCUTS } from "@/lib/shortcuts";
import { CloseIcon } from "@/components/icons";
import { KeySequence } from "@/components/Tooltip";
import { Button } from "@/components/ui";

/** The "?" dialog: every keyboard shortcut, plus a way to replay the tour. */
export default function ShortcutsDialog({ onClose, onStartTour }: { onClose: () => void; onStartTour: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeButton.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      previous?.focus?.();
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-[rgb(2_6_23/0.55)]" onClick={onClose} aria-hidden />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="kf-shortcuts-title"
        className="relative max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div>
            <h2 id="kf-shortcuts-title" className="text-sm font-semibold text-slate-900">
              Keyboard shortcuts
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">They work anywhere except while you are typing in a field.</p>
          </div>
          <button
            ref={closeButton}
            onClick={onClose}
            className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            aria-label="Close keyboard shortcuts"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="grid gap-6 px-5 py-4 sm:grid-cols-2">
          <section>
            <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Go to a page</h3>
            <ul className="space-y-1.5">
              {GO_SHORTCUTS.map((s) => (
                <li key={s.href} className="flex items-center justify-between gap-3 text-sm text-slate-700">
                  <span>{s.label}</span>
                  <KeySequence keys={["g", s.key]} />
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Anywhere</h3>
            <ul className="space-y-2.5">
              {GENERAL_SHORTCUTS.map((s) => (
                <li key={s.label} className="flex items-start justify-between gap-3 text-sm text-slate-700">
                  <span>{s.label}</span>
                  <KeySequence keys={s.keys} className="shrink-0" />
                </li>
              ))}
            </ul>
          </section>
        </div>

        <div className="flex items-center justify-between gap-3 border-t border-slate-100 px-5 py-3">
          <p className="text-xs text-slate-500">New here? The tour shows where everything is.</p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              onClose();
              onStartTour();
            }}
          >
            Take the tour
          </Button>
        </div>
      </div>
    </div>
  );
}
