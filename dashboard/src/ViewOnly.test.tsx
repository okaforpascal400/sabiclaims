import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { decisionPanel, held, showClaim } from "./claimTesting";
import { VIEW_ONLY_NOTE } from "./components/ViewOnly";
import { endSession, takeSession } from "./fakeAuth";
import { Refusal, guest, renderAt, sent, stubApi } from "./testing";

// The Guest Reviewer, the live site's demo login, sees every page but no
// action: each is replaced by a short note, and the backend refuses them too.
// A visitor signs in as the guest with one click, or at /demo.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const AS_GUEST = { "GET /api/me": guest };
const SESSION = {
  access_token: "guest-access",
  refresh_token: "guest-refresh",
};

it("shows the guest the queue with a note in place of starting a dispatch", async () => {
  stubApi({
    ...AS_GUEST,
    "GET /api/claims": [],
    "GET /api/dispatches/latest": null,
  });
  renderAt("/");
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(screen.queryByRole("button", { name: "Start a dispatch" })).toBeNull();
});

it("shows the guest the scoreboard but not the evaluation form", async () => {
  stubApi({ ...AS_GUEST, "GET /api/evaluations": [] });
  renderAt("/scoreboard");
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(
    screen.queryByRole("button", { name: "Start an evaluation" }),
  ).toBeNull();
});

it("shows the guest the chats but not the intake evaluation button", async () => {
  stubApi({
    ...AS_GUEST,
    "GET /api/whatsapp/chats": [],
    "GET /api/intake-evaluations": [],
  });
  renderAt("/whatsapp");
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(
    screen.queryByRole("button", { name: "Start an intake evaluation" }),
  ).toBeNull();
});

it("gives the guest no phone in the simulator", async () => {
  const fetchMock = stubApi(AS_GUEST);
  renderAt("/whatsapp/simulator");
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(screen.queryByLabelText("Customer")).toBeNull();
  expect(sent(fetchMock, "GET /api/simulator/customers")).toEqual([]);
});

it("shows the guest a held payment with the note in place of sign-off and send back", async () => {
  const { routes } = showClaim(held);
  routes["GET /api/me"] = guest;
  const panel = await decisionPanel();
  expect(await panel.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(panel.queryByRole("button", { name: "Sign off" })).toBeNull();
  expect(panel.queryByRole("button", { name: "Send back" })).toBeNull();
});

it("shows the guest the settings read only, with the note", async () => {
  stubApi(AS_GUEST);
  renderAt("/settings");
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
});

it("signs a visitor in as the guest with one click on the sign-in page", async () => {
  endSession();
  const fetchMock = stubApi({
    ...AS_GUEST,
    "POST /api/demo/session": SESSION,
    "GET /api/claims": [],
    "GET /api/dispatches/latest": null,
  });
  renderAt("/sign-in");
  fireEvent.click(await screen.findByRole("button", { name: "View the demo" }));
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(takeSession).toHaveBeenLastCalledWith(SESSION);
  const [, init] = fetchMock.mock.calls.find(
    ([path]) => path === "/api/demo/session",
  ) ?? [undefined, undefined];
  expect(new Headers(init?.headers).has("Authorization")).toBe(false);
});

it("opens the app as the guest at /demo, in place of whoever was signed in", async () => {
  // The tests start signed in, so the demo's request must leave that sign-in out.
  const fetchMock = stubApi({
    ...AS_GUEST,
    "POST /api/demo/session": SESSION,
    "GET /api/claims": [],
    "GET /api/dispatches/latest": null,
  });
  renderAt("/demo");
  expect(
    await screen.findByRole("heading", { name: "Claims queue", level: 1 }),
  ).toBeDefined();
  expect(await screen.findByText(VIEW_ONLY_NOTE)).toBeDefined();
  expect(takeSession).toHaveBeenLastCalledWith(SESSION);
  const demoCalls = fetchMock.mock.calls.filter(
    ([path]) => path === "/api/demo/session",
  );
  expect(demoCalls).toHaveLength(1);
  const [[, init]] = demoCalls;
  expect(new Headers(init?.headers).has("Authorization")).toBe(false);
});

it("says when the demo can't open, with a way to sign in", async () => {
  endSession();
  stubApi({
    "POST /api/demo/session": new Refusal(404, "There's no demo login here"),
  });
  renderAt("/demo");
  expect((await screen.findByRole("alert")).textContent).toBe(
    "There's no demo login here",
  );
  expect(screen.getByRole("link", { name: "Go to sign in" })).toBeDefined();
});
