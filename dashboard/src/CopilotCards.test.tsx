import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { CARD_KINDS, MAY_HAVE_HAPPENED, PROPOSALS, REPLY_BOX } from "./copilot";
import type { CardKind, Confirmation, ProposedAction } from "./conversation";
import {
  CONVERSATION_PATH,
  confirmation,
  conversation,
  openSidebar,
  openedBefore,
  showConversation,
  sidebar,
  step,
  turn,
  waiting,
} from "./copilotTesting";
import { Refusal, renderAt, sent, stubApi } from "./testing";

// The Copilot's cards in the sidebar: each step's card, the answer, formatted,
// and the confirmation card an action waits on, with how the action went.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const SOURCE = {
  file: "policy_wording.md",
  system: "Policy administration",
  owner: "Head of product",
  reviewed: "2026-09-01",
};

it("shows each card with its kind, call and state", async () => {
  showConversation(
    turn({
      status: "working",
      answer: null,
      steps: [
        step({ step_id: 1 }),
        step({
          step_id: 2,
          tool: "read_section",
          kind: "context",
          input: "policy_wording 3",
          answer: '{"title": "Trip delay"}',
          sources: [SOURCE],
        }),
        step({
          step_id: 3,
          tool: "start_dispatch",
          kind: "action",
          input: "10",
          status: "refused",
          answer: null,
          reason: "A dispatch is running",
        }),
        step({
          step_id: 4,
          tool: "list_steps",
          status: "failed",
          reason: "It broke",
        }),
        step({
          step_id: 5,
          tool: "list_claims",
          input: "",
          status: "working",
          seconds: 2.5,
        }),
      ],
    }),
  );
  const copilot = await openSidebar();
  const list = within(await copilot.findByRole("list", { name: "Steps" }));
  const [lookup, read, action, failed, working] = list.getAllByRole("listitem");
  expect(lookup.textContent).toContain("get_claim CLM-1012");
  expect(within(lookup).getByLabelText("Done")).toBeDefined();
  expect(lookup.textContent).toContain("0.4 s");
  expect(action.className).toContain("card-action");
  expect(within(action).getByText("Refused")).toBeDefined();
  expect(action.textContent).toContain("A dispatch is running");
  expect(within(failed).getByText("Failed")).toBeDefined();
  expect(failed.textContent).toContain("It broke");
  expect(within(working).getByLabelText("Working")).toBeDefined();
  expect(working.textContent).toContain("2.5 s");
  const open = within(read).getByRole("button");
  expect(open.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(open);
  expect(open.getAttribute("aria-expanded")).toBe("true");
  expect(within(read).getByText("Asked")).toBeDefined();
  expect(within(read).getByText("Came back")).toBeDefined();
  expect(read.textContent).toContain("policy_wording.md");
  expect(read.textContent).toContain(
    "Policy administration, owned by the Head of product",
  );
});

it.each(Object.entries(CARD_KINDS))(
  "marks a %s card with its icon",
  async (kind, { label }) => {
    showConversation(turn({ steps: [step({ kind: kind as CardKind })] }));
    const card = within(
      await (await openSidebar()).findByRole("list", { name: "Steps" }),
    );
    expect(card.getByLabelText(label).tagName).toBe("svg");
  },
);

it("shows the working indicator while the turn works and no card does", async () => {
  showConversation(turn({ status: "working", answer: null, steps: [step()] }));
  const copilot = await openSidebar();
  expect(await copilot.findByText("Working")).toBeDefined();
  cleanup();
  showConversation(
    turn({
      status: "working",
      answer: null,
      steps: [step({ status: "working" })],
    }),
  );
  await (await openSidebar()).findByLabelText("Working");
  expect(sidebar().queryByText("Working")).toBeNull();
});

const ANSWER = [
  "CLM-1003 needs you:",
  "",
  "- It is held for sign-off.",
  "",
  "| Claim | Payout |",
  "| --- | --- |",
  "| CLM-1003 | $3,750.00 |",
].join("\n");

it("formats the answer with claim links and its small print", async () => {
  showConversation(turn({ answer: ANSWER }));
  const copilot = await openSidebar();
  const [link] = await copilot.findAllByRole("link", { name: "CLM-1003" });
  expect(link.getAttribute("href")).toBe("/claims/CLM-1003");
  expect(copilot.getByRole("table")).toBeDefined();
  expect(copilot.getByText("It is held for sign-off.")).toBeDefined();
  expect(copilot.getByText("4 model calls, $0.0021, 12 seconds")).toBeDefined();
});

it("links only to our own pages, each claim id once, and leaves another site as words", async () => {
  showConversation(
    turn({
      answer:
        "See [CLM-1003](/claims/CLM-1003), https://example.com/a?b=1, [the guide](//example.com/claims) and [the form](/\\\\example.com/form).",
    }),
  );
  const copilot = await openSidebar();
  const links = await copilot.findAllByRole("link");
  expect(links.map((link) => link.getAttribute("href"))).toEqual([
    "/claims/CLM-1003",
    // A page of our own that isn't there, not the other site.
    "/%5Cexample.com/form",
  ]);
  expect(document.querySelector(".answer a a")).toBeNull();
  expect(document.querySelector(".answer")?.textContent).toContain("the guide");
  expect(document.querySelector(".answer")?.textContent).toContain("the form");
});

it("loads no image an answer asks for, whichever way it's written", async () => {
  showConversation(
    turn({
      answer:
        "Here it is. ![Lena](https://example.com/a.png?name=Lena) ![b][b] <img src='https://example.com/c.png'>\n\n[b]: https://example.com/b.png",
    }),
  );
  const copilot = await openSidebar();
  expect(await copilot.findByText(/Here it is/)).toBeDefined();
  expect(document.querySelector(".answer img")).toBeNull();
  expect(document.querySelector(".answer a")).toBeNull();
});

it("shows the confirmation card from the app's records and answers its own turn", async () => {
  const fetchMock = showConversation(
    turn({ turn_id: "turn-0" }),
    waiting({ turn_id: "turn-1", number: 2 }),
  );
  const card = within(
    await screen.findByRole("region", { name: "Confirm: Sign-off" }),
  );
  expect(card.getByRole("link", { name: "CLM-1003" })).toBeDefined();
  expect(card.getByText("Sign off this payout?")).toBeDefined();
  expect(card.getByText("Lena Fischer")).toBeDefined();
  expect(card.getByText("$3,750.00")).toBeDefined();
  expect(card.getByText(confirmation.text ?? "")).toBeDefined();
  fireEvent.click(card.getByRole("button", { name: "Confirm" }));
  await waitFor(() => {
    expect(sent(fetchMock, `POST ${CONVERSATION_PATH}/confirmation`)).toEqual([
      { turn_id: "turn-1", answer: "confirm", text: null },
    ]);
  });
  fireEvent.click(card.getByRole("button", { name: "Cancel" }));
  await waitFor(() => {
    expect(
      sent(fetchMock, `POST ${CONVERSATION_PATH}/confirmation`),
    ).toContainEqual({
      turn_id: "turn-1",
      answer: "cancel",
      text: null,
    });
  });
});

const ANSWERED_AT = "2026-10-10T09:01:00.000+00:00";
type Changes = Parameters<typeof turn>[0];

async function outcomeFor(answered: Changes) {
  cleanup();
  showConversation(
    waiting({
      status: "working",
      answered_at: ANSWERED_AT,
      confirmation_answer: "confirm",
      ...answered,
    }),
  );
  return within(
    await screen.findByRole("region", { name: "Confirm: Sign-off" }),
  );
}

const result = (status: "done" | "refused" | "unknown", text: string) => ({
  confirmation_result: { status, text, run_id: null },
});
const PAID = "Signed off and paid $3,750.00";
const NOT_WAITING = "Claim CLM-1003 is not waiting for sign-off";
const CLAIM_CHANGED = "The claim changed since the card was shown";
// What each answered card says, and why, from the app's record alone.
const OUTCOMES: [string, Changes, string][] = [
  ["still being carried out", {}, "Working on it"],
  ["done", result("done", PAID), PAID],
  [
    "done though the Copilot then stopped",
    { ...result("done", PAID), status: "failed", failure: "It broke" },
    PAID,
  ],
  [
    "refused by the app",
    { ...result("refused", NOT_WAITING), status: "done" },
    `Not done ${NOT_WAITING}`,
  ],
  [
    "not known",
    { ...result("unknown", "The answer was lost"), status: "done" },
    "Not known The answer was lost",
  ],
  [
    "stopped with nothing recorded",
    { status: "stopped" },
    `Not known ${MAY_HAVE_HAPPENED}`,
  ],
  [
    "a step that says done with nothing recorded",
    {
      status: "done",
      steps: [step({ tool: "sign_off_claim", kind: "action" })],
    },
    `Not known ${MAY_HAVE_HAPPENED}`,
  ],
  ["canceled", { confirmation_answer: "cancel", status: "done" }, "Canceled"],
  [
    "canceled as it lapsed",
    {
      confirmation_answer: "cancel",
      canceled_because: CLAIM_CHANGED,
      status: "done",
    },
    `Canceled ${CLAIM_CHANGED}`,
  ],
];

it.each(OUTCOMES)(
  "says how an action went: %s",
  async (_, answered, outcome) => {
    const card = await outcomeFor(answered);
    expect(card.getByRole("status").textContent).toBe(outcome);
    expect(card.queryByRole("button", { name: "Confirm" })).toBeNull();
  },
);

it.each(Object.keys(PROPOSALS) as ProposedAction[])(
  "asks for Confirm before %s, and does nothing until it's pressed",
  async (action) => {
    const proposed: Confirmation = {
      action,
      claim_id: null,
      facts: [{ label: "Claims", value: "26" }],
      text: "Look again at the wage line.",
    };
    const fetchMock = showConversation(waiting({ confirmation: proposed }));
    const { ask, name } = PROPOSALS[action];
    const card = within(
      await screen.findByRole("region", { name: `Confirm: ${name}` }),
    );
    expect(card.getByText(ask)).toBeDefined();
    expect(card.getByText("26")).toBeDefined();
    expect(card.queryByRole("link")).toBeNull();
    expect(card.getByRole("button", { name: "Cancel" })).toBeDefined();
    const posts = () =>
      fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts()).toEqual([]);
    fireEvent.click(card.getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(posts()).toHaveLength(1);
    });
  },
);

it("shows a refused answer on the card that was answered, and no other, and reads the conversation again", async () => {
  openedBefore();
  const fetchMock = stubApi({
    [`GET ${CONVERSATION_PATH}`]: conversation(
      waiting({
        turn_id: "turn-0",
        status: "done",
        answered_at: ANSWERED_AT,
        confirmation_answer: "cancel",
      }),
      waiting({ turn_id: "turn-1", number: 2 }),
    ),
    [`POST ${CONVERSATION_PATH}/confirmation`]: new Refusal(
      409,
      "The claim changed",
    ),
  });
  renderAt("/settings");
  await screen.findByRole("button", { name: "Confirm" });
  const [earlier, waitingCard] = screen.getAllByRole("region", {
    name: "Confirm: Sign-off",
  });
  fireEvent.click(within(waitingCard).getByRole("button", { name: "Confirm" }));
  expect(
    await within(waitingCard).findByText("The claim changed"),
  ).toBeDefined();
  expect(within(earlier).queryByText("The claim changed")).toBeNull();
  await waitFor(() => {
    expect(sent(fetchMock, `GET ${CONVERSATION_PATH}`)).toHaveLength(2);
  });
});

const REPLY: Confirmation = {
  action: "reply_to_customer",
  claim_id: "CLM-1902",
  facts: [{ label: "To", value: "Tyler Brooks" }],
  text: "Thanks, Tyler. We have your receipt.",
};

const replyCard = async () =>
  within(
    await screen.findByRole("region", { name: "Confirm: WhatsApp message" }),
  );

it("sends a message to a customer as the handler left it on the card", async () => {
  const fetchMock = showConversation(waiting({ confirmation: REPLY }));
  const card = await replyCard();
  const box = card.getByRole<HTMLTextAreaElement>("textbox", {
    name: REPLY_BOX,
  });
  expect(box.value).toBe(REPLY.text);
  const confirm = card.getByRole<HTMLButtonElement>("button", {
    name: "Confirm",
  });
  fireEvent.change(box, { target: { value: "  " } });
  expect(confirm.disabled).toBe(true);
  fireEvent.change(box, { target: { value: "Hi Tyler, all received." } });
  fireEvent.click(confirm);
  await waitFor(() => {
    expect(sent(fetchMock, `POST ${CONVERSATION_PATH}/confirmation`)).toEqual([
      { turn_id: "turn-1", answer: "confirm", text: "Hi Tyler, all received." },
    ]);
  });
});

it("keeps the handler's words on the card when the app refuses them", async () => {
  openedBefore();
  const why = 'The message says "we\'ll pay"';
  stubApi({
    [`GET ${CONVERSATION_PATH}`]: conversation(
      waiting({ confirmation: REPLY }),
    ),
    [`POST ${CONVERSATION_PATH}/confirmation`]: new Refusal(409, why),
  });
  renderAt("/settings");
  const card = await replyCard();
  const box = card.getByRole<HTMLTextAreaElement>("textbox", {
    name: REPLY_BOX,
  });
  fireEvent.change(box, { target: { value: "We'll pay you." } });
  fireEvent.click(card.getByRole("button", { name: "Confirm" }));
  expect(await card.findByText(why)).toBeDefined();
  expect(box.value).toBe("We'll pay you.");
});

it("shows the message that was sent, and no box, once it's answered", async () => {
  showConversation(
    waiting({
      status: "done",
      confirmation: REPLY,
      confirmation_answer: "confirm",
      ...result("done", "Sent to the customer on WhatsApp"),
    }),
  );
  const card = await replyCard();
  expect(card.queryByRole("textbox")).toBeNull();
  expect(card.getByText(REPLY.text ?? "")).toBeDefined();
});
