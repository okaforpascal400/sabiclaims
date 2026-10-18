import { expect, test } from "@playwright/test";
import { nextStarted, sendSimulatedText, started, stopTheWork } from "./api";
import { HANDLERS, signedInAs } from "./handlers";

// A customer's messages through the phone simulator take the same path as
// Meta's: the date of birth is checked in the backend, and only then is the
// stand-in for the agent asked to take the chat's messages, which it plays as
// the intake agent would. A claim made on the simulator lands in the queue, and
// its page shows the chat.

const MAYA = "+1 201 555 0143";
const TYLER = "Tyler Brooks (+1 615 555 0169)";
const SIMULATOR_OFF =
  "The phone simulator is off while WhatsApp is set up, so it never reaches a real customer.";

test.afterEach(async ({ request }) => {
  await stopTheWork(request);
});

test("a message through the simulator reaches the agent once the chat is confirmed", async ({
  request,
}) => {
  const before = (await started(request)).length;
  await sendSimulatedText(request, MAYA, "hi, my suitcase never arrived");
  expect(await started(request)).toHaveLength(before);
  await sendSimulatedText(request, MAYA, "03/14/1988");
  const payload = await nextStarted(request, before);
  expect(payload).toEqual({
    operation: "take_message",
    chat_id: expect.stringMatching(/^chat-/),
    turn_id: expect.any(String),
  });
  const response = await request.get(
    `/api/simulator/chats/${encodeURIComponent(MAYA)}`,
    { headers: await signedInAs(request, HANDLERS.dana) },
  );
  await expect(response).toBeOK();
  const chat = (await response.json()) as {
    chat_id: string;
    customer_name: string;
    messages: { text: string }[];
  };
  expect(chat.chat_id).toBe(payload.chat_id);
  expect(chat.customer_name).toBe("Maya Patel");
  expect(chat.messages.map((message) => message.text)).not.toContain(
    "03/14/1988",
  );
});

test("as Tyler Brooks on the simulator, a message, a photo and Submit claim put a claim in the queue", async ({
  page,
}) => {
  await page.goto("/whatsapp/simulator");
  await page
    .getByRole("combobox", { name: "Customer" })
    .selectOption({ label: TYLER });
  const phone = page.getByRole("region", { name: "Tyler Brooks's phone" });
  const box = phone.getByRole("textbox", { name: "Message" });
  const send = async (text: string) => {
    await box.fill(text);
    await phone.getByRole("button", { name: "Send", exact: true }).click();
  };
  await send("hi, my flight home got cancelled");
  await expect(
    phone.getByText(/please tell us your date of birth/),
  ).toBeVisible();
  await send("02/08/1995");
  await expect(
    phone.getByText("Thank you. Please send a photo of your receipts."),
  ).toBeVisible();
  await phone
    .getByRole("combobox", { name: "Photo" })
    .selectOption("tyler_hotel_receipt.jpg");
  await phone.getByRole("button", { name: "Send photo" }).click();
  await expect(
    phone.getByRole("img", { name: "What the customer sent" }),
  ).toBeVisible();
  await page
    .getByRole("group", { name: "The summary's buttons" })
    .getByRole("button", { name: "Submit claim" })
    .click();
  const submitted = phone.getByText(/^Thank you\. Your claim is CLM-\d{4}\.$/);
  await expect(submitted).toBeVisible();
  const reply = String(await submitted.textContent());
  expect(reply).toMatch(/CLM-\d{4}/);
  const claimId = reply.replace(/^.*(CLM-\d{4}).*$/, "$1");
  await expect(
    page.getByRole("group", { name: "The summary's buttons" }),
  ).toHaveCount(0);

  await page.goto("/");
  await page.getByRole("link", { name: claimId }).click();
  await expect(page.getByText("Came in on WhatsApp")).toBeVisible();
  const chat = page.getByRole("region", { name: "WhatsApp chat" });
  await expect(
    chat.getByText("hi, my flight home got cancelled"),
  ).toBeVisible();
  await expect(
    chat.getByRole("heading", { name: "Bayview Airport Hotel receipt" }),
  ).toBeVisible();
  await expect(chat.getByText("Pressed Submit claim")).toBeVisible();
});

// The backend with the four WhatsApp settings set says the simulator is off,
// as its unit tests check; here the dashboard is given that answer.
test("with the WhatsApp settings set, there's no Simulator in the header and the simulator says it's off", async ({
  page,
}) => {
  await page.route("**/api/whatsapp/mode", (route) =>
    route.fulfill({ json: { simulator: false } }),
  );
  await page.goto("/whatsapp/simulator");
  await expect(page.getByText(SIMULATOR_OFF)).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "WhatsApp" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Simulator" })).toHaveCount(0);
});
