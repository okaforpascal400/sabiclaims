import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  STORED_AS,
  currentPass,
  dropPass,
  followPass,
  savePass,
} from "./demoPass";

// The demo pass is kept in this browser while it lasts, and dropped, signing the
// visitor out, when it expires or can't be read.

const NOW = new Date("2026-12-19T12:00:00Z");
const inHours = (hours: number) =>
  new Date(NOW.getTime() + hours * 3_600_000).toISOString();

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
  localStorage.clear();
});

afterEach(() => {
  dropPass();
  vi.useRealTimers();
});

it("keeps a pass while it lasts", () => {
  savePass({ token: "pass-1", expires_at: inHours(4) });
  expect(currentPass()).toBe("pass-1");
  vi.setSystemTime(new Date(inHours(3.99)));
  expect(currentPass()).toBe("pass-1");
});

it("drops a pass once it has expired", () => {
  savePass({ token: "pass-1", expires_at: inHours(4) });
  vi.setSystemTime(new Date(inHours(4)));
  expect(currentPass()).toBeUndefined();
  expect(localStorage).toHaveLength(0);
});

it("tells its followers when a pass is saved, and when it expires", () => {
  const listener = vi.fn();
  const stop = followPass(listener);
  savePass({ token: "pass-1", expires_at: inHours(4) });
  expect(listener).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(4 * 3_600_000 - 1);
  expect(listener).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(1);
  expect(listener).toHaveBeenCalledTimes(2);
  expect(currentPass()).toBeUndefined();
  stop();
});

it("drops a pass kept from an earlier visit once it expires", () => {
  localStorage.setItem(
    STORED_AS,
    JSON.stringify({ token: "pass-1", expires_at: inHours(1) }),
  );
  const listener = vi.fn();
  const stop = followPass(listener);
  vi.advanceTimersByTime(3_600_000);
  expect(listener).toHaveBeenCalledTimes(1);
  expect(currentPass()).toBeUndefined();
  stop();
});

it("takes a pass that can't be read as no pass", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  localStorage.setItem(STORED_AS, "not json");
  expect(currentPass()).toBeUndefined();
  localStorage.setItem(
    STORED_AS,
    JSON.stringify({ token: "pass-1", expires_at: "whenever" }),
  );
  expect(currentPass()).toBeUndefined();
  expect(localStorage).toHaveLength(0);
  warn.mockRestore();
});

it("follows a pass saved or dropped in another tab", () => {
  const listener = vi.fn();
  const stop = followPass(listener);
  localStorage.setItem(
    STORED_AS,
    JSON.stringify({ token: "pass-1", expires_at: inHours(4) }),
  );
  window.dispatchEvent(new StorageEvent("storage", { key: STORED_AS }));
  expect(listener).toHaveBeenCalledTimes(1);
  window.dispatchEvent(new StorageEvent("storage", { key: "something-else" }));
  expect(listener).toHaveBeenCalledTimes(1);
  stop();
  window.dispatchEvent(new StorageEvent("storage", { key: STORED_AS }));
  expect(listener).toHaveBeenCalledTimes(1);
});
