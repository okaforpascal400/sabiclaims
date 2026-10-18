import { expect, test } from "@playwright/test";
import { nextStarted, sendSimulatedText, started, stopTheWork } from "./api";
import { HANDLERS, signedInAs } from "./handlers";

// A customer's messages through the phone simulator's route take the same path
// as Meta's: the date of birth is checked in the backend, and only then is the
// stand-in for the agent asked to take the chat's messages.

const TYLER = "+1 615 555 0169";

test.afterEach(async ({ request }) => {
  await stopTheWork(request);
});

test("a message through the simulator reaches the agent once the chat is confirmed", async ({
  request,
}) => {
  const before = (await started(request)).length;
  await sendSimulatedText(request, TYLER, "hi, my flight home got cancelled");
  expect(await started(request)).toHaveLength(before);
  await sendSimulatedText(request, TYLER, "02/08/1995");
  const payload = await nextStarted(request, before);
  expect(payload).toEqual({
    operation: "take_message",
    chat_id: expect.stringMatching(/^chat-/),
    turn_id: expect.any(String),
  });
  const response = await request.get(
    `/api/simulator/chats/${encodeURIComponent(TYLER)}`,
    { headers: await signedInAs(request, HANDLERS.dana) },
  );
  await expect(response).toBeOK();
  const chat = (await response.json()) as {
    chat_id: string;
    customer_name: string;
    messages: { text: string }[];
  };
  expect(chat.chat_id).toBe(payload.chat_id);
  expect(chat.customer_name).toBe("Tyler Brooks");
  expect(chat.messages.map((message) => message.text)).not.toContain(
    "02/08/1995",
  );
});
