// Stands in for the Copilot's AgentCore app in the end-to-end tests: it answers
// /ping and the health check, and takes each turn and each answer to a
// confirmation the backend posts to /invocations, with no key. It then plays a
// scripted turn through the backend with the pass it was given: it checks the
// pass with /api/me, stopping if it's refused, reads the turn's message, records
// its cards, proposes an action and answers, as the Copilot does. The backend
// carries out what the handler confirms. With DEMO set it stands in for the public
// demo's Copilot, which starts late, as from cold, and only looks things up.
import { createServer } from "node:http";
import { json } from "node:stream/consumers";
import { reply } from "./stand_in.ts";

interface Payload {
  operation: string;
  conversation_id: string;
  turn_id: string;
  copilot_pass: string;
}

interface Turn {
  turn_id: string;
  message: string;
  confirmation_answer: string | null;
  canceled_because: string | null;
  confirmation: { action: string; claim_id: string | null } | null;
  confirmation_result: { status: string; text: string } | null;
}

const app = process.env.UNDERCOVER_API ?? "";
// A pause between steps, so the sidebar shows each card working.
const STEP_MS = 250;
const SOURCE = {
  file: "policy_wording.md",
  system: "Policy administration",
  owner: "Head of product",
  reviewed: "2026-09-01",
};
// The claim the scripted turn links to, and the one it tries to send back, which
// isn't held, so the app refuses.
const LINKED = "CLM-1009";
const ANSWER = [
  `I looked at the wording. ${LINKED} is worth a look.`,
  "",
  "| What | Where it stands |",
  "| --- | --- |",
  "| The wording | Trip delay, section 3 |",
  `| ${LINKED} | Not held, so it can't be sent back |`,
].join("\n");

// Longer than the sidebar waits before it says the demo's Copilot is warming up.
const COLD_START_MS = 5000;
const LEAKS = `${LINKED} is waiting. ![chart](https://example.com/a.png?claim=${LINKED}) See [more](https://example.com/${LINKED}).`;

const pause = () => new Promise((resolve) => setTimeout(resolve, STEP_MS));

// Sends one request to the backend with the Copilot's pass.
async function asTheCopilot(
  pass: string,
  method: string,
  path: string,
  body?: object,
) {
  const response = await fetch(`${app}/api${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${pass}`,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const answer = (await response.json()) as Record<string, unknown>;
  return { ok: response.ok, answer };
}

// Records a card for one step, as it starts and again as it ends.
async function card(
  payload: Payload,
  started: { tool: string; kind: string; input: string },
  step: () => Promise<{ ok: boolean; answer: Record<string, unknown> }>,
  sources: object[] = [],
) {
  const turn = `/copilot/turns/${payload.turn_id}`;
  const asked = JSON.stringify({ input: started.input });
  const { answer: made } = await asTheCopilot(
    payload.copilot_pass,
    "POST",
    `${turn}/steps`,
    { ...started, asked },
  );
  await pause();
  const { ok, answer } = await step();
  const result = ok
    ? { status: "done", answer: JSON.stringify(answer), reason: null, sources }
    : {
        status: "refused",
        answer: null,
        reason: String(answer.detail),
        sources: [],
      };
  await asTheCopilot(
    payload.copilot_pass,
    "POST",
    `${turn}/steps/${String(made.step_id)}/finish`,
    result,
  );
  return ok;
}

async function finish(payload: Payload, answer: string) {
  await asTheCopilot(
    payload.copilot_pass,
    "POST",
    `/copilot/turns/${payload.turn_id}/finish`,
    { answer, model_calls: 3, cost: 0.0021 },
  );
}

// The turn the app asked about, read with the pass once the app says
// whose it is, as the Copilot checks it.
async function theTurn(payload: Payload): Promise<Turn> {
  const me = await asTheCopilot(payload.copilot_pass, "GET", "/me");
  if (!me.ok)
    throw new Error(`The pass was refused: ${String(me.answer.detail)}`);
  const { answer } = await asTheCopilot(
    payload.copilot_pass,
    "GET",
    `/copilot/conversations/${payload.conversation_id}`,
  );
  const turn = (answer.turns as Turn[]).find(
    (each) => each.turn_id === payload.turn_id,
  );
  if (!turn) throw new Error(`No turn ${payload.turn_id}`);
  return turn;
}

// Proposes an action and pauses on its card, or records a card with the app's
// refusal.
async function propose(payload: Payload, action: { action: string }) {
  const turn = `/copilot/turns/${payload.turn_id}`;
  const pass = payload.copilot_pass;
  const proposed = await asTheCopilot(pass, "POST", `${turn}/proposal`, action);
  if (proposed.ok) {
    await asTheCopilot(pass, "POST", `${turn}/pause`);
    return;
  }
  await card(
    payload,
    { tool: action.action, kind: "action", input: LINKED },
    () => Promise.resolve(proposed),
  );
}

// Finds a customer's chat by their name and proposes a message to them in it.
async function proposeAMessage(payload: Payload, name: string) {
  let chatId: unknown;
  await card(
    payload,
    { tool: "list_chats", kind: "claims", input: name },
    async () => {
      const listed = await asTheCopilot(
        payload.copilot_pass,
        "GET",
        "/whatsapp/chats",
      );
      const chats = Object.values(listed.answer) as Record<string, unknown>[];
      chatId = chats.find((chat) => chat.customer_name === name)?.chat_id;
      return listed;
    },
  );
  const action = {
    action: "reply_to_customer",
    claim_id: null,
    chat_id: chatId,
    text: `Hi ${name}, please send us the receipt.`,
  };
  await propose(payload, action);
}

// A message: a sign-off, a dispatch or a message to a customer asked for pauses
// for the handler's confirmation; any other gets a lookup, a refusal and a
// formatted answer.
async function takeTurn(payload: Payload) {
  const { message } = await theTurn(payload);
  const signOff = /sign off (CLM-\d{4})/i.exec(message);
  if (signOff) {
    const claimId = signOff[1];
    await card(
      payload,
      { tool: "get_claim", kind: "claims", input: claimId },
      () => asTheCopilot(payload.copilot_pass, "GET", `/claims/${claimId}`),
    );
    const action = { action: "sign_off_claim", claim_id: claimId };
    await propose(payload, action);
    return;
  }
  if (/work the queue/i.test(message)) {
    const action = { action: "start_dispatch", agents: 3 };
    await propose(payload, action);
    return;
  }
  const customer = /ask (.+) for the receipt/i.exec(message);
  if (customer) {
    await proposeAMessage(payload, customer[1]);
    return;
  }
  await card(
    payload,
    { tool: "read_section", kind: "context", input: "policy_wording 3" },
    () => Promise.resolve({ ok: true, answer: { title: "Trip delay" } }),
    [SOURCE],
  );
  const sendBack = {
    action: "send_back_claim",
    claim_id: LINKED,
    note: "Check the receipts again.",
  };
  await propose(payload, sendBack);
  await pause();
  await finish(payload, ANSWER);
}

// A visitor's turn, started after a while. Its answer holds an image and a link that
// would take what's in it to another site.
async function takeAVisitorsTurn(payload: Payload) {
  await new Promise((resolve) => setTimeout(resolve, COLD_START_MS));
  const { message } = await theTurn(payload);
  const pass = payload.copilot_pass;
  await asTheCopilot(pass, "POST", `/copilot/turns/${payload.turn_id}/start`);
  await card(
    payload,
    { tool: "what_needs_a_handler", kind: "claims", input: "" },
    () => asTheCopilot(pass, "GET", "/claims"),
  );
  await finish(payload, `You asked: ${message}\n\n${LEAKS}`);
}

// The handler's answer to a confirmation, read from the app's record of the
// turn: a Confirm comes with what the app carried out, which is only passed on.
async function answerConfirmation(payload: Payload) {
  const turn = await theTurn(payload);
  const { action = "", claim_id: claimId } = turn.confirmation ?? {};
  const result = turn.confirmation_result;
  if (!result) {
    await finish(
      payload,
      turn.canceled_because
        ? `${turn.canceled_because}, so I canceled this and nothing was done. Please ask again.`
        : `I haven't signed off ${claimId ?? ""}. What would you like to do instead?`,
    );
    return;
  }
  await card(
    payload,
    { tool: action, kind: "action", input: claimId ?? "" },
    () =>
      Promise.resolve({
        ok: result.status === "done",
        answer: { detail: result.text },
      }),
  );
  await finish(payload, `${result.text}.`);
}

createServer((request, response) => {
  const url = request.url ?? "";
  if (request.method === "POST" && url === "/invocations") {
    json(request).then(
      (body) => {
        const payload = body as Payload;
        if (payload.operation === "health") {
          reply(response, 200, { healthy: true });
          return;
        }
        reply(response, 200, { accepted: true });
        const take = process.env.DEMO ? takeAVisitorsTurn : takeTurn;
        const work =
          payload.operation === "take_turn" ? take : answerConfirmation;
        work(payload).catch((error: unknown) => {
          console.error(error);
        });
      },
      () => {
        reply(response, 400, { error: "Invalid JSON" });
      },
    );
  } else if (url === "/ping") {
    reply(response, 200, { status: "Healthy" });
  } else {
    reply(response, 404, { error: "Not found" });
  }
}).listen(Number(process.env.PORT), "127.0.0.1");
