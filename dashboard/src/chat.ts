// The WhatsApp chats as the backend gives them to the dashboard: the WhatsApp
// page's list, one chat with every message either way, and the phone
// simulator's customers.

export const chatStatuses = [
  "confirming",
  "collecting",
  "waiting_to_submit",
  "submitted",
  "closed",
] as const;
export type ChatStatus = (typeof chatStatuses)[number];

// The customer's text, photo, PDF, voice note or press of a button, or our
// reply, summary, buttons or template, or a handler's own message.
export type MessageKind =
  | "text"
  | "photo"
  | "document"
  | "voice"
  | "button"
  | "reply"
  | "summary"
  | "buttons"
  | "template"
  // A handler's own message, which they confirmed in the Copilot.
  | "handler_reply";

// What the intake side read from a photo or a PDF.
export interface ReadDocument {
  readable: boolean;
  problem: string | null;
  name: string | null;
  type: string | null;
  content: string | null;
}

// What the check for hidden instructions found in a message.
export interface Screening {
  reason: string;
  instructions_found: boolean;
}

export interface MediaInfo {
  mime_type: string;
  filename: string | null;
  // In bytes, once it's downloaded.
  size: number | null;
}

export interface ChatMessage {
  message_id: number;
  direction: "in" | "out";
  kind: MessageKind;
  text: string | null;
  transcript: string | null;
  document: ReadDocument | null;
  screening: Screening | null;
  // The template it was sent as, if any.
  template: string | null;
  buttons: string[];
  media: MediaInfo | null;
  taken_in: boolean;
  turn_id: string | null;
  created_at: string;
}

export interface Chat {
  // Null before the number first writes.
  chat_id: string | null;
  phone: string;
  // Once the chat is confirmed.
  customer_name: string | null;
  status: ChatStatus;
  simulated: boolean;
  // The claim its newest draft became.
  claim_id: string | null;
  messages: ChatMessage[];
}

export interface ChatLine {
  chat_id: string;
  phone: string;
  customer_name: string | null;
  status: ChatStatus;
  simulated: boolean;
  // Its newest draft's one line, if any.
  summary: string | null;
  claim_id: string | null;
  customer_wrote_at: string | null;
}

export interface WhatsAppMode {
  // The phone simulator is on, as no WhatsApp settings are set.
  simulator: boolean;
}

export interface SimulatorCustomer {
  customer_id: string;
  name: string;
  phone: string;
}

// One thing the intake agent was scored on in a scenario, and whether it got it.
export interface Mark {
  name: string;
  passed: boolean;
}

export interface ScenarioResult {
  scenario_id: string;
  title: string;
  chat_id: string;
  marks: Mark[];
  cost: number;
  seconds: number;
  // The customer's texts the check read, and those of them it flagged.
  ordinary_checked: number;
  ordinary_flagged: number;
}

// An intake evaluation of the scripted customers in data/whatsapp/, with each
// scenario's result so far.
export interface IntakeEvaluation {
  evaluation_id: string;
  status: "running" | "finished" | "stopped";
  started_at: string;
  finished_at: string | null;
  stopped_because: string | null;
  results: ScenarioResult[];
}

// A photo, PDF or voice note sent as a customer in the simulator.
export interface SimulatedMedia {
  number: string;
  mime_type: string;
  filename: string | null;
  caption: string | null;
  // Base64.
  content: string;
}

// The buttons under the summary waiting for the customer, or none while no
// summary waits.
export function waitingButtons(chat: Chat): string[] {
  if (chat.status !== "waiting_to_submit") return [];
  const shown = chat.messages.findLast(
    (message) => message.direction === "out" && message.kind === "buttons",
  );
  return shown?.buttons ?? [];
}
