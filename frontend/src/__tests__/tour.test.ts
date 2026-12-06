import { beforeEach, describe, expect, it, vi } from "vitest";
import { isTourDone, markTourDone, placeCard, startTour, TOUR_KEY, TOUR_START_EVENT, TOUR_STEPS } from "@/lib/tour";

beforeEach(() => localStorage.clear());

describe("tour state", () => {
  it("is not done until marked, then stays done", () => {
    expect(isTourDone()).toBe(false);
    markTourDone();
    expect(isTourDone()).toBe(true);
    expect(localStorage.getItem(TOUR_KEY)).toBe("1");
  });

  it("counts as done when storage is blocked, so it never nags", () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(isTourDone()).toBe(true);
    spy.mockRestore();
  });

  it("startTour fires the start event", () => {
    const listener = vi.fn();
    window.addEventListener(TOUR_START_EVENT, listener);
    startTour();
    window.removeEventListener(TOUR_START_EVENT, listener);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("steps have unique ids and start and end with a centred card", () => {
    const ids = TOUR_STEPS.map((s) => s.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(TOUR_STEPS[0].target).toBeUndefined();
    expect(TOUR_STEPS[TOUR_STEPS.length - 1].target).toBeUndefined();
    for (const s of TOUR_STEPS) {
      expect(s.title.length).toBeGreaterThan(0);
      expect(s.body.length).toBeGreaterThan(0);
    }
  });
});

describe("placeCard", () => {
  const viewport = { width: 1200, height: 800 };
  const card = { width: 340, height: 200 };

  it("centres the card when there is no target", () => {
    expect(placeCard(null, card, viewport)).toEqual({ top: 300, left: 430, placement: "center" });
  });

  it("puts the card to the right of a sidebar item, vertically centred on it", () => {
    const pos = placeCard({ top: 300, left: 10, width: 230, height: 40 }, card, viewport);
    expect(pos.placement).toBe("right");
    expect(pos.left).toBe(10 + 230 + 14);
    expect(pos.top).toBe(300 + 20 - 100);
  });

  it("keeps the card inside the viewport near the bottom edge", () => {
    const pos = placeCard({ top: 760, left: 10, width: 230, height: 30 }, card, viewport);
    expect(pos.placement).toBe("right");
    expect(pos.top).toBe(800 - 200 - 12);
  });

  it("goes below when there is no room on the right", () => {
    const pos = placeCard({ top: 100, left: 900, width: 280, height: 40 }, card, viewport);
    expect(pos.placement).toBe("bottom");
    expect(pos.top).toBe(100 + 40 + 14);
    expect(pos.left).toBe(1200 - 340 - 12); // clamped
  });

  it("goes above when there is no room on the right or below", () => {
    const pos = placeCard({ top: 650, left: 900, width: 280, height: 40 }, card, viewport);
    expect(pos.placement).toBe("top");
    expect(pos.top).toBe(650 - 14 - 200);
  });

  it("never returns a position off a small screen", () => {
    const small = { width: 360, height: 640 };
    const pos = placeCard({ top: 50, left: 0, width: 360, height: 40 }, { width: 336, height: 220 }, small);
    expect(pos.left).toBeGreaterThanOrEqual(12);
    expect(pos.left + 336).toBeLessThanOrEqual(360 - 12 + 0.001);
    expect(pos.top).toBeGreaterThanOrEqual(12);
  });
});
