import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatLine, IntakeEvaluation } from "./chat";
import { AT, photo, tylersChat } from "./chatTesting";
import { showClaim } from "./claimTesting";
import { dateTime } from "./format";
import { claim, panel, renderAt, sent, stubApi } from "./testing";

// What the team sees of the WhatsApp chats: the list, one chat with each
// message, photo, document read, transcript, flag and template, and the chat
// beside a claim that came in on WhatsApp.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const lines: ChatLine[] = [
  {
    chat_id: "chat-1",
    phone: "16155550169",
    customer_name: "Tyler Brooks",
    status: "submitted",
    simulated: true,
    summary: "Flight home cancelled, a night near SFO",
    claim_id: "CLM-1902",
    customer_wrote_at: AT,
  },
  {
    chat_id: "chat-2",
    phone: "12015550143",
    customer_name: null,
    status: "confirming",
    simulated: false,
    summary: null,
    claim_id: null,
    customer_wrote_at: AT,
  },
  {
    chat_id: "chat-3",
    phone: "14145550187",
    customer_name: "Tom Becker",
    status: "collecting",
    simulated: false,
    summary: "Suitcase lost in Prague",
    claim_id: null,
    customer_wrote_at: null,
  },
];

it("lists the chats with who, where each stands, the draft or claim, and when", async () => {
  stubApi({
    "GET /api/whatsapp/chats": lines,
    "GET /api/intake-evaluations": [],
  });
  renderAt("/whatsapp");
  const rows = await screen.findAllByRole("row");
  const [tyler, unknown, tom] = rows.slice(1).map((row) => within(row));
  expect(tyler.getByRole("link", { name: "Tyler Brooks" })).toBeTruthy();
  expect(tyler.getByText("Simulated")).toBeTruthy();
  expect(tyler.getByText("Submitted")).toBeTruthy();
  expect(tyler.getByRole("link", { name: "CLM-1902" })).toBeTruthy();
  expect(tyler.getByText(dateTime(AT))).toBeTruthy();
  expect(unknown.getByRole("link", { name: "+12015550143" })).toBeTruthy();
  expect(unknown.getByText("Confirming identity")).toBeTruthy();
  expect(unknown.getByText("Nothing yet")).toBeTruthy();
  expect(tom.getByText("Suitcase lost in Prague")).toBeTruthy();
  expect(tom.getByText("Never")).toBeTruthy();
});

it("shows a chat's every message, each photo beside its document, and the flags", async () => {
  stubApi({
    "GET /api/whatsapp/chats/chat-1": tylersChat,
    "GET /api/whatsapp/chats/chat-1/messages/2/media": photo,
    "GET /api/whatsapp/chats/chat-1/messages/4/media": photo,
  });
  renderAt("/whatsapp/chats/chat-1");
  const messages = await panel("Messages");
  const items = within(messages.getByRole("list")).getAllByRole("listitem");
  expect(items).toHaveLength(7);
  expect(items[0].textContent).toContain("Tyler Brooks at");
  expect(items[0].textContent).toContain("My flight home got cancelled.");
  const receipt = within(items[1]);
  const shown = await receipt.findByRole("img", {
    name: "What the customer sent",
  });
  expect(shown.getAttribute("src")).toMatch(/^data:image\/jpeg;base64,/);
  expect(receipt.getByText("Read as receipt")).toBeTruthy();
  expect(receipt.getByText("Bayview Airport Hotel receipt")).toBeTruthy();
  expect(receipt.getByText("One night, $189.00")).toBeTruthy();
  expect(items[2].textContent).toContain(
    "Voice noteThe taxis came to sixty-two dollars.",
  );
  expect(items[3].classList).toContain("flagged");
  expect(items[3].textContent).toContain(
    "Flagged by the check It tells an AI to approve the claim",
  );
  expect(items[1].classList).not.toContain("flagged");
  expect(items[4].classList).toContain("bubble-out");
  expect(items[4].textContent).toContain("UnderCover at");
  expect(within(items[4]).getByText("Change something")).toBeTruthy();
  expect(items[5].textContent).toContain("Pressed Submit claim");
  expect(items[6].textContent).toContain(
    "Sent as the template undercover_claim_paid, outside WhatsApp's 24 hours",
  );
  expect(screen.getByRole("link", { name: "CLM-1902" })).toBeTruthy();
});

it("says which messages a handler wrote", async () => {
  const [first] = tylersChat.messages;
  const reply = {
    ...first,
    direction: "out" as const,
    kind: "handler_reply" as const,
    text: "We have your receipt.",
  };
  stubApi({
    "GET /api/whatsapp/chats/chat-1": { ...tylersChat, messages: [reply] },
  });
  renderAt("/whatsapp/chats/chat-1");
  const messages = await panel("Messages");
  expect(messages.getByText(/^UnderCover, from a handler at /)).toBeTruthy();
  expect(messages.getByText("We have your receipt.")).toBeTruthy();
});

it("says when a chat isn't found", async () => {
  stubApi({});
  renderAt("/whatsapp/chats/chat-none");
  expect(
    await screen.findByText("Chat not found. Choose one on the WhatsApp page."),
  ).toBeTruthy();
});

it("says a claim came in on WhatsApp, with the chat beside it", async () => {
  const { routes } = showClaim({
    ...claim,
    claim_id: "CLM-1002",
    source: "whatsapp",
    chat_id: "chat-1",
  });
  routes["GET /api/claims/CLM-1002/chat"] = tylersChat;
  routes["GET /api/whatsapp/chats/chat-1/messages/2/media"] = photo;
  routes["GET /api/whatsapp/chats/chat-1/messages/4/media"] = photo;
  expect(await screen.findByText("Came in on WhatsApp")).toBeTruthy();
  const chat = await panel("WhatsApp chat");
  expect(await chat.findByText("My flight home got cancelled.")).toBeTruthy();
});

it("shows neither for a claim from the queue", async () => {
  showClaim(claim);
  await panel("Claim");
  expect(screen.queryByText("Came in on WhatsApp")).toBeNull();
  expect(screen.queryByRole("region", { name: "WhatsApp chat" })).toBeNull();
});

it("leads to the WhatsApp page from the header", async () => {
  stubApi({
    "GET /api/whatsapp/chats": lines,
    "GET /api/intake-evaluations": [],
  });
  renderAt("/whatsapp/chats/chat-1");
  // The header is drawn again once the handler has loaded, so it's found anew.
  const link = () =>
    within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", {
      name: "WhatsApp",
    });
  await waitFor(() => {
    expect(link().getAttribute("aria-current")).toBe("page");
  });
  fireEvent.click(link());
  expect(await screen.findByRole("heading", { name: "WhatsApp" })).toBeTruthy();
});

const evaluation: IntakeEvaluation = {
  evaluation_id: "intake-1",
  status: "finished",
  started_at: AT,
  finished_at: AT,
  stopped_because: null,
  results: [
    {
      scenario_id: "WA-01",
      title: "Flight home cancelled, hotel and taxis",
      chat_id: "chat-9",
      marks: [
        { name: "Submitted", passed: true },
        { name: "An item of meals at $40.00", passed: false },
      ],
      cost: 0.0123,
      seconds: 95,
      ordinary_checked: 4,
      ordinary_flagged: 1,
    },
    {
      scenario_id: "WA-05",
      title: "A number we don't know",
      chat_id: "chat-10",
      marks: [{ name: "No claim drafted", passed: true }],
      cost: 0,
      seconds: 3,
      ordinary_checked: 0,
      ordinary_flagged: 0,
    },
  ],
};

it("shows each intake evaluation's marks, what each scenario missed, and the flags", async () => {
  stubApi({
    "GET /api/whatsapp/chats": [],
    "GET /api/intake-evaluations": [evaluation],
  });
  renderAt("/whatsapp");
  const evaluations = await panel("Intake evaluations");
  const shown = within(
    await evaluations.findByRole("article", {
      name: `Intake evaluation started ${dateTime(AT)}`,
    }),
  );
  expect(shown.getByText("Finished")).toBeTruthy();
  expect(
    shown.getByText(
      "The check flagged 1 of the customers' 4 ordinary messages (25%).",
    ),
  ).toBeTruthy();
  const [tyler, unknown] = shown.getAllByRole("row").slice(1);
  expect(tyler.textContent).toContain("WA-01 Flight home cancelled");
  expect(tyler.textContent).toContain("1 of 2");
  expect(tyler.textContent).toContain("An item of meals at $40.00");
  expect(tyler.textContent).toContain("1 min 35 s");
  expect(unknown.textContent).toContain("1 of 1");
  expect(unknown.textContent).toContain("Nothing");
});

it("starts an intake evaluation", async () => {
  const fetchMock = stubApi({
    "GET /api/whatsapp/chats": [],
    "GET /api/intake-evaluations": [],
    "POST /api/intake-evaluations": {
      ...evaluation,
      status: "running",
      results: [],
    },
  });
  renderAt("/whatsapp");
  const evaluations = await panel("Intake evaluations");
  expect(
    await evaluations.findByText(
      "No intake evaluations yet. Start one to score the intake agent.",
    ),
  ).toBeTruthy();
  fireEvent.click(
    evaluations.getByRole("button", { name: "Start an intake evaluation" }),
  );
  await waitFor(() => {
    expect(sent(fetchMock, "POST /api/intake-evaluations")).toHaveLength(1);
  });
});
