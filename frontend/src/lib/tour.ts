/**
 * The first-run product tour: its steps, whether this browser has seen it, and
 * where to place the step card next to the highlighted element. The positioning
 * is plain arithmetic so it can be unit-tested without a browser.
 */

export const TOUR_KEY = "kf_tour_done";
/** Fired on window to (re)start the tour from anywhere, e.g. a "Take the tour" button. */
export const TOUR_START_EVENT = "kf:start-tour";

export interface TourStep {
  id: string;
  /** value of the data-tour attribute to highlight; none = a centred card */
  target?: string;
  title: string;
  body: string;
}

export const TOUR_STEPS: TourStep[] = [
  {
    id: "welcome",
    title: "Welcome to KnowledgeFlow",
    body: "A one-minute tour of where everything is. Use the buttons or the arrow keys, and press Esc to skip.",
  },
  {
    id: "workspace",
    target: "workspace",
    title: "Pick a workspace",
    body: "Everything is scoped to the workspace chosen here: documents, chats, the knowledge graph and evaluations. Switch it to see another team's library.",
  },
  {
    id: "upload",
    target: "nav-/upload",
    title: "Start by adding documents",
    body: "Upload PDFs, text files, scans or images. Text, tables and scanned pages (OCR) are extracted, split into chunks and indexed for search.",
  },
  {
    id: "documents",
    target: "nav-/documents",
    title: "Your library",
    body: "Every document with its status: queued, processing, processed or failed. The Inspector shows the exact chunks that search works with.",
  },
  {
    id: "chat",
    target: "nav-/chat",
    title: "Ask questions",
    body: "Chat answers only from your documents and lists its sources. Follow-up questions like \"what about its price?\" understand the conversation, and \"Search in\" limits it to chosen documents.",
  },
  {
    id: "agent",
    target: "nav-/agent",
    title: "Let the agent choose",
    body: "The agent picks the right tool for each question (document search, the knowledge graph, file search, library stats or a calculator) and shows every step it took.",
  },
  {
    id: "graph",
    target: "nav-/graph",
    title: "See how things connect",
    body: "People, companies and projects found in your documents, and the links between them. Every link is backed by a passage you can open.",
  },
  {
    id: "labs",
    target: "section-labs",
    title: "Labs for tuning",
    body: "Try chunking settings, compare search methods side by side, and measure answer quality with recall, MRR and NDCG.",
  },
  {
    id: "status",
    target: "status",
    title: "Status and theme",
    body: "The dot shows whether the backend is reachable. The buttons on the right open the shortcuts, replay this tour and switch light, dark or system theme. Your account menu below has Log out.",
  },
  {
    id: "help",
    target: "help",
    title: "Shortcuts and this tour",
    body: "Press ? at any time to see keyboard shortcuts, for example g then c to open Chat. The compass button replays this tour.",
  },
  {
    id: "done",
    title: "You're ready",
    body: "Upload a document, then ask your first question in Chat.",
  },
];

export function isTourDone(): boolean {
  try {
    return window.localStorage.getItem(TOUR_KEY) === "1";
  } catch {
    return true; // storage blocked: don't show the tour on every page load
  }
}

export function markTourDone(): void {
  try {
    window.localStorage.setItem(TOUR_KEY, "1");
  } catch {
    // storage blocked: nothing to remember
  }
}

export function startTour(): void {
  window.dispatchEvent(new CustomEvent(TOUR_START_EVENT));
}

export interface Rect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export interface Size {
  width: number;
  height: number;
}

export type Placement = "right" | "bottom" | "top" | "center";

/**
 * Where the step card goes: to the right of the target if it fits, otherwise
 * below, otherwise above; always kept inside the viewport. No target = centred.
 */
export function placeCard(
  target: Rect | null,
  card: Size,
  viewport: Size,
  gap = 14,
  margin = 12
): { top: number; left: number; placement: Placement } {
  const clamp = (value: number, size: number, max: number) =>
    Math.max(margin, Math.min(value, max - size - margin));

  if (!target) {
    return {
      top: clamp((viewport.height - card.height) / 2, card.height, viewport.height),
      left: clamp((viewport.width - card.width) / 2, card.width, viewport.width),
      placement: "center",
    };
  }

  const right = target.left + target.width + gap;
  if (right + card.width <= viewport.width - margin) {
    return {
      top: clamp(target.top + target.height / 2 - card.height / 2, card.height, viewport.height),
      left: right,
      placement: "right",
    };
  }

  const below = target.top + target.height + gap;
  if (below + card.height <= viewport.height - margin) {
    return { top: below, left: clamp(target.left, card.width, viewport.width), placement: "bottom" };
  }

  return {
    top: clamp(target.top - gap - card.height, card.height, viewport.height),
    left: clamp(target.left, card.width, viewport.width),
    placement: "top",
  };
}
