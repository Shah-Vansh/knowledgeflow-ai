/**
 * Keyboard shortcuts. Pages are reached with two-key "go to" sequences (press g,
 * then a letter), the way many web apps do it, so single letters never fire by
 * accident while reading. Nothing fires while the user is typing in a field or
 * holding Ctrl / Cmd / Alt, so browser and OS shortcuts keep working.
 */

export interface GoShortcut {
  key: string;
  href: string;
  label: string;
}

/** "g" then key → page. Letters follow the page name where possible. */
export const GO_SHORTCUTS: GoShortcut[] = [
  { key: "h", href: "/", label: "Dashboard" },
  { key: "c", href: "/chat", label: "Chat" },
  { key: "q", href: "/query", label: "Quick answer" },
  { key: "a", href: "/agent", label: "Agent" },
  { key: "k", href: "/graph", label: "Knowledge graph" },
  { key: "u", href: "/upload", label: "Upload" },
  { key: "d", href: "/documents", label: "Documents" },
  { key: "i", href: "/inspector", label: "Inspector" },
  { key: "w", href: "/workspaces", label: "Workspaces" },
  { key: "s", href: "/chunking-lab", label: "Chunking lab" },
  { key: "r", href: "/retrieval-lab", label: "Retrieval lab" },
  { key: "e", href: "/eval", label: "Evaluation" },
  { key: "x", href: "/experiments", label: "Experiments" },
];

export interface GeneralShortcut {
  keys: string[];
  label: string;
}

export const GENERAL_SHORTCUTS: GeneralShortcut[] = [
  { keys: ["/"], label: "Jump to the question box on this page" },
  { keys: ["?"], label: "Show keyboard shortcuts" },
  { keys: ["t"], label: "Switch theme (light, dark, system)" },
  { keys: ["Esc"], label: "Close a dialog or the tour" },
];

/** The keys to show for a page, e.g. ["g", "c"] for Chat; undefined if it has none. */
export function goKeysFor(href: string): string[] | undefined {
  const match = GO_SHORTCUTS.find((s) => s.href === href);
  return match ? ["g", match.key] : undefined;
}

export type ShortcutAction =
  | { type: "navigate"; href: string }
  | { type: "focus-search" }
  | { type: "help" }
  | { type: "theme" };

/** How long after "g" the second key still counts. */
export const SEQUENCE_TIMEOUT_MS = 1500;

/**
 * Turns a stream of key presses into actions. Pure apart from its own small
 * state, so it is easy to test: feed(key, timestamp) returns an action or null.
 */
export function createShortcutMatcher(timeoutMs: number = SEQUENCE_TIMEOUT_MS) {
  let pendingSince: number | null = null;
  const byKey = new Map(GO_SHORTCUTS.map((s) => [s.key, s.href]));

  return {
    /** true while waiting for the second key of a "g" sequence */
    get pending(): boolean {
      return pendingSince !== null;
    },
    reset() {
      pendingSince = null;
    },
    feed(key: string, now: number): ShortcutAction | null {
      if (pendingSince !== null) {
        const fresh = now - pendingSince <= timeoutMs;
        pendingSince = null;
        if (fresh) {
          const href = byKey.get(key);
          return href ? { type: "navigate", href } : null;
        }
        // too late: treat this key as a fresh press below
      }
      if (key === "g") {
        pendingSince = now;
        return null;
      }
      if (key === "/") return { type: "focus-search" };
      if (key === "?") return { type: "help" };
      if (key === "t") return { type: "theme" };
      return null;
    },
  };
}

const TEXT_INPUT_TYPES = new Set(["", "text", "search", "email", "password", "number", "url", "tel", "date", "time"]);

/** true when the key press belongs to a field the user is typing in. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!target || !(target as HTMLElement).tagName) return false;
  const el = target as HTMLElement;
  if (el.isContentEditable) return true;
  const tag = el.tagName.toLowerCase();
  if (tag === "textarea" || tag === "select") return true;
  if (tag === "input") return TEXT_INPUT_TYPES.has(((el as HTMLInputElement).type || "").toLowerCase());
  return false;
}

/** true when a keydown should be left alone (typing, modifier keys, IME input). */
export function shouldIgnoreKey(event: Pick<KeyboardEvent, "ctrlKey" | "metaKey" | "altKey" | "isComposing" | "target" | "defaultPrevented">): boolean {
  return event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.isComposing || isTypingTarget(event.target);
}

/** Focuses the main question/search box of the current page, if it has one. */
export function focusPrimaryInput(root: ParentNode = document): boolean {
  const main = root.querySelector("main") ?? root;
  const fields = Array.from(
    main.querySelectorAll<HTMLElement>('textarea, input[type="text"], input[type="search"], input:not([type])')
  ).filter((el) => !(el as HTMLInputElement).disabled && el.getClientRects().length > 0);
  const field = fields[0];
  if (!field) return false;
  field.focus();
  return true;
}
