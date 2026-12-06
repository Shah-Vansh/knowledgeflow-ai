import { describe, expect, it } from "vitest";
import {
  createShortcutMatcher,
  focusPrimaryInput,
  GO_SHORTCUTS,
  goKeysFor,
  isTypingTarget,
  SEQUENCE_TIMEOUT_MS,
  shouldIgnoreKey,
} from "@/lib/shortcuts";

describe("shortcut matcher", () => {
  it("g then a letter opens that page", () => {
    const m = createShortcutMatcher();
    expect(m.feed("g", 1000)).toBeNull();
    expect(m.pending).toBe(true);
    expect(m.feed("c", 1200)).toEqual({ type: "navigate", href: "/chat" });
    expect(m.pending).toBe(false);
  });

  it("the second key only counts within the timeout", () => {
    const m = createShortcutMatcher();
    m.feed("g", 0);
    expect(m.feed("c", SEQUENCE_TIMEOUT_MS + 1)).toBeNull();
  });

  it("a late key is still handled as a fresh press", () => {
    const m = createShortcutMatcher();
    m.feed("g", 0);
    expect(m.feed("?", SEQUENCE_TIMEOUT_MS + 50)).toEqual({ type: "help" });
  });

  it("an unknown second key does nothing and clears the sequence", () => {
    const m = createShortcutMatcher();
    m.feed("g", 0);
    expect(m.feed("z", 10)).toBeNull();
    expect(m.pending).toBe(false);
    // and "t" right after an unknown sequence key is a normal press again
    expect(m.feed("t", 20)).toEqual({ type: "theme" });
  });

  it("g then t navigates instead of switching the theme", () => {
    const m = createShortcutMatcher();
    m.feed("g", 0);
    expect(m.feed("t", 10)).toBeNull();
  });

  it("single keys: / focus, ? help, t theme; plain letters do nothing", () => {
    const m = createShortcutMatcher();
    expect(m.feed("/", 0)).toEqual({ type: "focus-search" });
    expect(m.feed("?", 0)).toEqual({ type: "help" });
    expect(m.feed("t", 0)).toEqual({ type: "theme" });
    expect(m.feed("c", 0)).toBeNull();
  });

  it("every page has a unique key and every key maps back to its page", () => {
    const keys = GO_SHORTCUTS.map((s) => s.key);
    expect(new Set(keys).size).toBe(keys.length);
    expect(new Set(GO_SHORTCUTS.map((s) => s.href)).size).toBe(GO_SHORTCUTS.length);
    for (const s of GO_SHORTCUTS) {
      const m = createShortcutMatcher();
      m.feed("g", 0);
      expect(m.feed(s.key, 1)).toEqual({ type: "navigate", href: s.href });
      expect(goKeysFor(s.href)).toEqual(["g", s.key]);
    }
    expect(goKeysFor("/nope")).toBeUndefined();
  });

  it("reset() drops a half-typed sequence", () => {
    const m = createShortcutMatcher();
    m.feed("g", 0);
    m.reset();
    expect(m.feed("c", 1)).toBeNull();
  });
});

describe("when to ignore keys", () => {
  const make = (html: string) => {
    document.body.innerHTML = html;
    return document.body.firstElementChild as HTMLElement;
  };

  it("text fields, textareas, selects and contenteditable count as typing", () => {
    expect(isTypingTarget(make("<input />"))).toBe(true);
    expect(isTypingTarget(make('<input type="search" />'))).toBe(true);
    expect(isTypingTarget(make("<textarea></textarea>"))).toBe(true);
    expect(isTypingTarget(make("<select><option>a</option></select>"))).toBe(true);
    const editable = make('<div contenteditable="true"></div>');
    Object.defineProperty(editable, "isContentEditable", { value: true });
    expect(isTypingTarget(editable)).toBe(true);
  });

  it("buttons, checkboxes and plain elements do not", () => {
    expect(isTypingTarget(make("<button>x</button>"))).toBe(false);
    expect(isTypingTarget(make('<input type="checkbox" />'))).toBe(false);
    expect(isTypingTarget(make("<div></div>"))).toBe(false);
    expect(isTypingTarget(null)).toBe(false);
  });

  it("modifier keys and IME composition are ignored", () => {
    const base = { ctrlKey: false, metaKey: false, altKey: false, isComposing: false, defaultPrevented: false, target: document.body };
    expect(shouldIgnoreKey(base)).toBe(false);
    expect(shouldIgnoreKey({ ...base, ctrlKey: true })).toBe(true);
    expect(shouldIgnoreKey({ ...base, metaKey: true })).toBe(true);
    expect(shouldIgnoreKey({ ...base, altKey: true })).toBe(true);
    expect(shouldIgnoreKey({ ...base, isComposing: true })).toBe(true);
    expect(shouldIgnoreKey({ ...base, defaultPrevented: true })).toBe(true);
    expect(shouldIgnoreKey({ ...base, target: make("<textarea></textarea>") })).toBe(true);
  });
});

describe("focusPrimaryInput", () => {
  it("focuses the first enabled text field inside main", () => {
    document.body.innerHTML =
      '<input id="outside" /><main><input id="off" disabled /><textarea id="q"></textarea><input id="later" /></main>';
    // jsdom has no layout; pretend every element is rendered
    for (const el of Array.from(document.querySelectorAll("input, textarea"))) {
      (el as HTMLElement).getClientRects = () => [{}] as unknown as DOMRectList;
    }
    expect(focusPrimaryInput()).toBe(true);
    expect(document.activeElement?.id).toBe("q");
  });

  it("returns false when the page has no field", () => {
    document.body.innerHTML = "<main><p>nothing to type in</p></main>";
    expect(focusPrimaryInput()).toBe(false);
  });
});
