import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Chat } from "./chat";
import { message, photo, tylersChat } from "./chatTesting";
import { SIMULATOR_OFF } from "./pages/SimulatorPage";
import { renderAt, type Routes, sent, stubApi } from "./testing";

// The phone simulator: a handler plays one of our customers, typing, sending a
// photo and pressing the summary's buttons, which show only while a summary
// waits; it isn't there at all while WhatsApp is set up.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const TYLER = "+1 615 555 0169";
const CHAT = `GET /api/simulator/chats/${encodeURIComponent(TYLER)}`;
const customers = [
  { customer_id: "CUS-3102", name: "Tyler Brooks", phone: TYLER },
  { customer_id: "CUS-3001", name: "Maya Patel", phone: "+1 201 555 0143" },
];

const waiting: Chat = {
  ...tylersChat,
  status: "waiting_to_submit",
  claim_id: null,
  messages: tylersChat.messages.slice(0, 5),
};

function showSimulator(chat: Chat, more: Routes = {}) {
  const fetchMock = stubApi({
    "GET /api/simulator/customers": customers,
    "GET /api/simulator/photos": [
      "tyler_hotel_receipt.jpg",
      "tyler_taxi_receipts.jpg",
    ],
    "GET /api/simulator/photos/tyler_taxi_receipts.jpg": photo,
    "GET /api/whatsapp/chats/chat-1/messages/2/media": photo,
    "GET /api/whatsapp/chats/chat-1/messages/4/media": photo,
    [CHAT]: chat,
    "POST /api/simulator/messages": chat,
    "POST /api/simulator/media": chat,
    "POST /api/simulator/buttons": chat,
    ...more,
  });
  renderAt("/whatsapp/simulator");
  return fetchMock;
}

const phone = async () =>
  within(await screen.findByRole("region", { name: "Tyler Brooks's phone" }));

it("shows the summary's buttons while a summary waits, and presses one", async () => {
  const fetchMock = showSimulator(waiting);
  await (await phone()).findByText("Shall I submit it?");
  const buttons = within(
    await screen.findByRole("group", { name: "The summary's buttons" }),
  );
  fireEvent.click(buttons.getByRole("button", { name: "Submit claim" }));
  await waitFor(() => {
    expect(sent(fetchMock, "POST /api/simulator/buttons")).toEqual([
      { number: TYLER, button: "Submit claim" },
    ]);
  });
});

it("shows no buttons once the summary is answered", async () => {
  showSimulator(tylersChat);
  const shown = await phone();
  await shown.findByText("Your claim CLM-1902 has been approved.");
  expect(
    screen.queryByRole("group", { name: "The summary's buttons" }),
  ).toBeNull();
});

it("shows no buttons while the draft is still being collected", async () => {
  showSimulator({
    ...waiting,
    status: "collecting",
    messages: [message(1, { text: "Hello" })],
  });
  const shown = await phone();
  await shown.findByText("Hello");
  expect(
    screen.queryByRole("group", { name: "The summary's buttons" }),
  ).toBeNull();
});

it("sends a message, and a photo from the scenarios as base64", async () => {
  const fetchMock = showSimulator({ ...waiting, messages: [] });
  const shown = await phone();
  await shown.findByText(/Write to UnderCover as/);
  fireEvent.change(shown.getByRole("textbox", { name: "Message" }), {
    target: { value: "  My flight was cancelled  " },
  });
  fireEvent.click(shown.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(sent(fetchMock, "POST /api/simulator/messages")).toEqual([
      { number: TYLER, text: "My flight was cancelled" },
    ]);
  });
  fireEvent.change(await shown.findByRole("combobox", { name: "Photo" }), {
    target: { value: "tyler_taxi_receipts.jpg" },
  });
  fireEvent.click(shown.getByRole("button", { name: "Send photo" }));
  await waitFor(() => {
    expect(sent(fetchMock, "POST /api/simulator/media")).toEqual([
      {
        number: TYLER,
        mime_type: "image/jpeg",
        filename: "tyler_taxi_receipts.jpg",
        caption: null,
        content: btoa("a photo"),
      },
    ]);
  });
});

it("plays the customer chosen", async () => {
  const maya = `GET /api/simulator/chats/${encodeURIComponent("+1 201 555 0143")}`;
  showSimulator(waiting, {
    [maya]: { ...waiting, customer_name: null, messages: [] },
  });
  await phone();
  fireEvent.change(screen.getByRole("combobox", { name: "Customer" }), {
    target: { value: "CUS-3001" },
  });
  expect(
    await screen.findByRole("region", { name: "Maya Patel's phone" }),
  ).toBeTruthy();
});

it("has the Simulator in the header while WhatsApp isn't set up", async () => {
  showSimulator(waiting);
  // The header is drawn again once the handler has loaded, so it's found anew.
  await waitFor(() => {
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Simulator" })).toBeTruthy();
  });
});

it("says the simulator is off while WhatsApp is set up, with no Simulator in the header", async () => {
  const fetchMock = stubApi({ "GET /api/whatsapp/mode": { simulator: false } });
  renderAt("/whatsapp/simulator");
  expect(await screen.findByText(SIMULATOR_OFF)).toBeTruthy();
  // The page asks, and the header as it's drawn while the handler loads and
  // again once they have.
  await waitFor(() => {
    expect(sent(fetchMock, "GET /api/whatsapp/mode")).toHaveLength(3);
  });
  const nav = screen.getByRole("navigation", { name: "Main" });
  expect(within(nav).queryByRole("link", { name: "Simulator" })).toBeNull();
  expect(screen.queryByRole("combobox", { name: "Customer" })).toBeNull();
});
