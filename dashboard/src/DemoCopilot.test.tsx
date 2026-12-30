import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  ASK,
  DEMO_NOTE,
  DEMO_QUESTIONS,
  NO_MESSAGES_LEFT,
  WAKING_AFTER_MS,
  WARMING_UP,
} from "./copilot";
import {
  CONVERSATION_ID,
  CONVERSATION_PATH,
  conversation,
  openSidebar,
  openedBefore,
  turn,
} from "./copilotTesting";
import {
  Refusal,
  type Routes,
  guest,
  renderAt,
  sent,
  stubApi,
} from "./testing";

// A visitor to the demo asks the demo's own Copilot, within its limits, and has
// nothing to confirm.

const DEMO = "/api/demo/copilot";
const START = `POST ${DEMO}/conversations`;
const ON = { on: true, messages_left: 10, message_length: 500 };
const WORKING = turn({
  status: "working",
  finished_at: null,
  seconds: null,
  answer: null,
  model_calls: null,
  cost: null,
});

function visit(routes: Routes = {}) {
  const fetchMock = stubApi({
    "GET /api/me": guest,
    [`GET ${DEMO}`]: ON,
    ...routes,
  });
  renderAt("/settings");
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("greets a visitor with what the demo's Copilot does and its limits", async () => {
  visit();
  const copilot = await openSidebar();
  expect(copilot.getByText("Hello.")).toBeDefined();
  expect(copilot.getByText(DEMO_NOTE)).toBeDefined();
  expect(copilot.getByText("10 messages left in this demo")).toBeDefined();
  expect(
    copilot.getByRole("button", { name: DEMO_QUESTIONS[0] }),
  ).toBeDefined();
  expect(copilot.queryByText(/have me do the work/)).toBeNull();
});

it.each([
  ["the demo has none", { ...ON, on: false }],
  ["the guest has no demo pass", new Refusal(403, "Only a visitor")],
])("shows a visitor no Copilot while %s", async (_, answer) => {
  const fetchMock = visit({ [`GET ${DEMO}`]: answer });
  await screen.findByRole("heading", { name: "Settings" });
  await waitFor(() => {
    expect(fetchMock.mock.calls.some(([path]) => path === DEMO)).toBe(true);
  });
  expect(screen.queryByRole("complementary", { name: "Copilot" })).toBeNull();
});

it("sends a visitor's messages to the demo's Copilot, and counts them again", async () => {
  const routes: Routes = {
    [START]: conversation(turn()),
    [`GET ${CONVERSATION_PATH}`]: conversation(turn()),
    [`POST ${DEMO}/conversations/${CONVERSATION_ID}/messages`]: conversation(
      turn(),
      turn({ turn_id: "turn-2", number: 2, message: "And now?" }),
    ),
  };
  const fetchMock = visit(routes);
  const copilot = await openSidebar();
  const reads = () => sent(fetchMock, `GET ${DEMO}`).length;
  expect(reads()).toBe(1);
  fireEvent.click(copilot.getByRole("button", { name: DEMO_QUESTIONS[0] }));
  await copilot.findByText("Nothing needs you today.");
  expect(sent(fetchMock, START)).toEqual([{ message: DEMO_QUESTIONS[0] }]);
  await waitFor(() => {
    expect(reads()).toBe(2);
  });
  const box = copilot.getByRole("textbox", { name: ASK });
  fireEvent.change(box, { target: { value: "And now?" } });
  expect(copilot.getByText("8 of 500 characters")).toBeDefined();
  expect(box.getAttribute("maxlength")).toBe("500");
  fireEvent.click(copilot.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(
      sent(fetchMock, `POST ${DEMO}/conversations/${CONVERSATION_ID}/messages`),
    ).toEqual([{ message: "And now?" }]);
  });
  expect(sent(fetchMock, "POST /api/copilot/conversations")).toEqual([]);
});

it("says why a message over a limit wasn't taken", async () => {
  const why = "The demo Copilot has reached today's limit. Come back tomorrow.";
  visit({ [START]: new Refusal(429, why) });
  const copilot = await openSidebar();
  fireEvent.click(copilot.getByRole("button", { name: DEMO_QUESTIONS[0] }));
  expect(await copilot.findByText(why)).toBeDefined();
});

it("takes no more once a visitor has used their messages", async () => {
  visit({ [`GET ${DEMO}`]: { ...ON, messages_left: 0 } });
  const copilot = await openSidebar();
  const box = copilot.getByPlaceholderText(NO_MESSAGES_LEFT);
  expect((box as HTMLTextAreaElement).disabled).toBe(true);
  const question = copilot.getByRole("button", { name: DEMO_QUESTIONS[0] });
  expect((question as HTMLButtonElement).disabled).toBe(true);
});

it.each([
  ["hasn't started on", WARMING_UP, null],
  ["is working on", "Working", "2026-10-10T09:00:20.000+00:00"],
])(
  "says after a few seconds of a message the Copilot %s: %s",
  async (_, words, taken_at) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    openedBefore(guest.handler_id);
    visit({
      [`GET ${CONVERSATION_PATH}`]: conversation({ ...WORKING, taken_at }),
    });
    const copilot = await openSidebar();
    expect(await copilot.findByText("Working")).toBeDefined();
    await act(() => vi.advanceTimersByTimeAsync(WAKING_AFTER_MS + 100));
    expect(copilot.getByText(words)).toBeDefined();
  },
);

it("never tells a handler that their own Copilot is warming up", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  openedBefore();
  stubApi({ [`GET ${CONVERSATION_PATH}`]: conversation(WORKING) });
  renderAt("/settings");
  const copilot = await openSidebar();
  expect(await copilot.findByText("Working")).toBeDefined();
  await act(() => vi.advanceTimersByTimeAsync(WAKING_AFTER_MS + 100));
  expect(copilot.queryByText(WARMING_UP)).toBeNull();
});
