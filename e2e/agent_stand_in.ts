// Stands in for the agent's AgentCore app in the end-to-end tests: it answers
// /ping, answers the health check, and takes every other payload the backend
// posts to /invocations with the agent's key, starting nothing and listing them
// at /api/started. On POST /api/stop it stops each run and round it was given
// that's still going, through the app's operations with the agent's key, and
// each intake turn, with the intake side's key, so the next test can start its
// own. It plays each intake turn it's given as the intake agent would, through
// the app's intake operations with the intake side's key: a message gets a reply
// asking for the receipts, a photo fills in Tyler Brooks's trip delay from
// data/whatsapp/scenarios.json and shows its summary, and Submit claim submits
// it.
import { createServer } from "node:http";
import { json } from "node:stream/consumers";
import type { Payload } from "./api";
import { intakeTurnPath, roundPath, runPath } from "./paths.ts";
import { reply } from "./stand_in.ts";

const started: Payload[] = [];
const app = process.env.UNDERCOVER_API ?? "";
const key = process.env.UNDERCOVER_API_KEY ?? "";
const intakeKey = process.env.UNDERCOVER_INTAKE_KEY ?? "";
const OVER = { reason: "The test is over" };
const ASK_FOR_RECEIPTS = "Thank you. Please send a photo of your receipts.";
const CHECKED = { reason: "Nothing found", instructions_found: false };
const HOTEL_RECEIPT = {
  readable: true,
  problem: null,
  name: "Bayview Airport Hotel receipt",
  type: "receipt",
  content: "One night on August 25, 2026: $189.00",
};
const TRIP_DELAY = {
  policy_id: "POL-2102",
  claim_type: "trip_delay",
  incident_date: "2026-08-25",
  incident_location: "San Francisco, California",
  summary: "Flight home cancelled, a night near SFO",
  story: "Northwind cancelled NW 1184 on Aug 25 and put me on the 7:10.",
};
const ITEMS = [
  ["Airport hotel, one night", "accommodation", 189],
  ["Taxis there and back", "transport", 62],
  ["Dinner at the airport", "meals", 40],
].map(([description, category, amount]) => ({
  description,
  category,
  amount,
  stated_amount: null,
  document_amount: null,
}));

interface IntakeTurn {
  operation: "take_message" | "answer_summary";
  messages: { message_id: number; kind: string; text: string | null }[];
}

// Stops one piece of work the stand-in was given, if it's still going; the app
// leaves one that isn't as it is.
async function stop(path: string) {
  const response = await fetch(`${app}${path}/failure`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-API-Key": key },
    body: JSON.stringify(OVER),
  });
  if (!response.ok)
    throw new Error(`${path}/failure answered ${String(response.status)}`);
}

// Stops an intake turn, if it's still working; the app answers a 409 for one
// that has ended, which it leaves as it is.
async function stopTurn(path: string) {
  const response = await fetch(`${app}${path}/failure`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Intake-Key": intakeKey,
    },
    body: JSON.stringify(OVER),
  });
  if (!response.ok && response.status !== 409)
    throw new Error(`${path}/failure answered ${String(response.status)}`);
}

// Sends one of the intake side's requests, with its key.
async function asIntake(method: string, path: string, body?: object) {
  const response = await fetch(`${app}${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-Intake-Key": intakeKey },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok)
    throw new Error(`${method} ${path} answered ${String(response.status)}`);
  return (await response.json()) as Record<string, unknown>;
}

// Plays one intake turn: takes in each of its messages as read and checked,
// then answers as the scenario goes, and finishes the turn.
async function playTurn(chatId: string, turnId: string) {
  const chat = `/api/intake/chats/${chatId}`;
  const turnPath = intakeTurnPath(chatId, turnId);
  const turn = (await asIntake("GET", turnPath)) as unknown as IntakeTurn;
  const photos = turn.messages.filter((message) => message.kind === "photo");
  for (const message of turn.messages)
    await asIntake(
      "POST",
      `${chat}/messages/${String(message.message_id)}/taken-in`,
      {
        transcript: null,
        document: message.kind === "photo" ? HOTEL_RECEIPT : null,
        screening: CHECKED,
      },
    );
  const reply = (text: string) =>
    asIntake("POST", `${turnPath}/replies`, { text });
  if (turn.operation === "answer_summary") {
    const claim = await asIntake("POST", `${chat}/draft/submission`);
    await reply(`Thank you. Your claim is ${String(claim.claim_id)}.`);
  } else if (photos.length > 0) {
    for (const photo of photos)
      await asIntake("POST", `${chat}/draft/documents`, {
        message_id: photo.message_id,
        name: HOTEL_RECEIPT.name,
        type: HOTEL_RECEIPT.type,
        content: HOTEL_RECEIPT.content,
      });
    await asIntake("PUT", `${chat}/draft`, TRIP_DELAY);
    await asIntake("PUT", `${chat}/draft/items`, { items: ITEMS });
    await asIntake("POST", `${chat}/draft/summary`);
  } else await reply(ASK_FOR_RECEIPTS);
  await asIntake("POST", `${turnPath}/finish`);
}

async function stopTheWork() {
  for (const payload of started) {
    if (payload.operation === "work_run")
      await stop(runPath(String(payload.run_id)));
    else if (typeof payload.round_id === "string")
      await stop(roundPath(payload.round_id));
    else if (
      typeof payload.chat_id === "string" &&
      typeof payload.turn_id === "string"
    )
      await stopTurn(intakeTurnPath(payload.chat_id, payload.turn_id));
  }
}

createServer((request, response) => {
  const url = request.url ?? "";
  if (request.method === "POST" && url === "/invocations") {
    json(request).then(
      (payload) => {
        const taken = payload as Payload;
        if (taken.operation === "health") {
          reply(response, 200, { healthy: true });
          return;
        }
        if (request.headers.authorization !== `Bearer ${key}`) {
          reply(response, 401, { detail: "This needs the agent's API key" });
          return;
        }
        started.push(taken);
        reply(response, 200, { accepted: true });
        if (
          typeof taken.chat_id === "string" &&
          typeof taken.turn_id === "string"
        )
          playTurn(taken.chat_id, taken.turn_id).catch((error: unknown) => {
            console.error(`The intake turn failed: ${String(error)}`);
          });
      },
      () => {
        reply(response, 400, { error: "Invalid JSON" });
      },
    );
  } else if (request.method === "POST" && url === "/api/stop") {
    stopTheWork().then(
      () => {
        reply(response, 200, { stopped: true });
      },
      (error: unknown) => {
        reply(response, 500, { error: String(error) });
      },
    );
  } else if (url === "/ping") {
    reply(response, 200, { status: "Healthy" });
  } else if (url === "/api/started") {
    reply(response, 200, started);
  } else {
    reply(response, 404, { error: "Not found" });
  }
}).listen(Number(process.env.PORT), "127.0.0.1");
