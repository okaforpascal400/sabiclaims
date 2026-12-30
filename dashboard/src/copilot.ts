import {
  BookOpen,
  Bot,
  Brain,
  FileText,
  type LucideIcon,
  Users,
  Zap,
} from "lucide-react";
import {
  type CardKind,
  type Conversation,
  type CopilotTurn,
  type ProposedAction,
  type TurnStatus,
  latestTurn,
} from "./conversation";
import { modelCost } from "./format";

// What the sidebar shows of each kind of card: its icon and what it's about.
export const CARD_KINDS: Record<CardKind, { icon: LucideIcon; label: string }> =
  {
    claims: { icon: FileText, label: "Claims" },
    customers: { icon: Users, label: "Customers and policies" },
    context: { icon: BookOpen, label: "The context layer" },
    work: { icon: Bot, label: "The agent's work" },
    memory: { icon: Brain, label: "Memory" },
    action: { icon: Zap, label: "Action" },
  };

// Whether the dashboard has the Copilot's sidebar: a deployment without the
// Copilot builds the dashboard with VITE_HIDE_COPILOT=true.
export function copilotShown(): boolean {
  return import.meta.env.VITE_HIDE_COPILOT !== "true";
}

// What this browser remembers of the sidebar for each handler: whether it is
// open, and the conversation open in it.
const OPEN = "undercover-copilot-open";
const CONVERSATION = "undercover-copilot-conversation";

const keyFor = (name: string, handlerId: string) => `${name}:${handlerId}`;

function read(name: string, handlerId: string): string | null {
  return localStorage.getItem(keyFor(name, handlerId));
}

function write(name: string, handlerId: string, value: string | undefined) {
  const key = keyFor(name, handlerId);
  if (value === undefined) localStorage.removeItem(key);
  else localStorage.setItem(key, value);
}

export function savedOpen(handlerId: string): boolean {
  return read(OPEN, handlerId) !== "false";
}

export function saveOpen(handlerId: string, open: boolean) {
  write(OPEN, handlerId, String(open));
}

export function savedConversation(handlerId: string): string | undefined {
  return read(CONVERSATION, handlerId) ?? undefined;
}

export function saveConversation(handlerId: string, id: string | undefined) {
  write(CONVERSATION, handlerId, id);
}

// How often the sidebar reads a conversation while the Copilot works on it.
export const ASK_EVERY_MS = 1000;
// The longest message the app takes.
export const MESSAGE_LENGTH = 4000;
// Below this width the sidebar opens over the page, and Escape closes it.
export const OVERLAY = "(width < 1100px)";
export const ASK = "Ask the Copilot";
export const STILL_WORKING = "The Copilot is working on your message";
export const ANSWER_FIRST = "Answer the confirmation first";
export const OPENING = "Opening the conversation";
export const STOPPED =
  "This turn stopped before it finished. Send a new message to carry on.";
export const NO_CONVERSATIONS =
  "No conversations yet. Ask the Copilot something to start one.";
export const SUGGESTED_QUESTIONS = [
  "What needs me today?",
  "How did the latest dispatch go?",
  "Are we meeting the success criteria we agreed?",
  "What does the policy wording say about baggage delays?",
];

// The same for a visitor to the demo, whose Copilot only looks things up.
export const GREETING =
  "Ask me about the queue, a claim or the policy wording, or have me do the work. I work as you, so I can see and do what you can.";
export const DEMO_GREETING =
  "Ask me about the queue, a claim, a chat or the policy wording, and I'll look it up in the demo's records.";
export const DEMO_QUESTIONS = [
  "What needs a handler today?",
  "Why was CLM-1018 referred to a handler?",
  "How did the latest dispatch go?",
  "What does the policy wording say about baggage delays?",
];
export const DEMO_NOTE =
  "Demo: it can look things up, but it can't change anything. Please don't enter personal details.";
export const NO_MESSAGES_LEFT = "You've used the messages in this demo";

export function messagesLeft(left: number): string {
  return `${String(left)} ${left === 1 ? "message" : "messages"} left in this demo`;
}

// The demo's Copilot sleeps between visitors, so a message it hasn't started on after
// this long is waking it up.
export const WAKING_AFTER_MS = 3000;
export const WARMING_UP = "Warming up, about 30 seconds...";

// Why the message box can't take a message yet, if it can't.
export function waitingFor(conversation?: Conversation): string | undefined {
  const status = latestTurn(conversation)?.status;
  if (status === "working") return STILL_WORKING;
  if (status === "waiting_for_confirmation") return ANSWER_FIRST;
  return undefined;
}

// Where the latest turn stands, as a screen reader is told it.
export const TURN_STATES: Record<TurnStatus, string> = {
  working: "The Copilot is working",
  waiting_for_confirmation: "Waiting for your confirmation",
  done: "The Copilot answered",
  failed: "The Copilot couldn't finish",
  stopped: "The Copilot stopped",
};

// The small print under an answer: its model calls, their cost and its time.
export function smallPrint(turn: CopilotTurn): string {
  const calls = turn.model_calls ?? 0;
  const seconds = Math.round(turn.seconds ?? 0);
  return [
    `${String(calls)} model ${calls === 1 ? "call" : "calls"}`,
    modelCost(turn.cost ?? 0),
    `${String(seconds)} ${seconds === 1 ? "second" : "seconds"}`,
  ].join(", ");
}

// Each action's card: what it asks before the handler answers, and its name
// after.
export const PROPOSALS: Record<ProposedAction, { ask: string; name: string }> =
  {
    sign_off_claim: { ask: "Sign off this payout?", name: "Sign-off" },
    send_back_claim: { ask: "Send this claim back?", name: "Send back" },
    start_dispatch: { ask: "Start a dispatch?", name: "Dispatch" },
    start_evaluation: { ask: "Start an evaluation?", name: "Evaluation" },
    check_success_criteria: {
      ask: "Start an evaluation to check the success criteria?",
      name: "Success criteria",
    },
    change_settings: { ask: "Change the settings?", name: "Settings change" },
    reply_to_customer: {
      ask: "Send this message on WhatsApp?",
      name: "WhatsApp message",
    },
  };

// The longest message to a customer the app takes, and its box on the card.
export const REPLY_LENGTH = 1000;
export const REPLY_BOX = "Message to the customer";

export const CARRYING_OUT = "Working on it";
export const CANCELED = "Canceled";
export const NOT_DONE = "Not done";
export const NOT_KNOWN = "Not known";
export const MAY_HAVE_HAPPENED =
  "This stopped partway, so check whether it was done.";

export interface Outcome {
  tone: "pending" | "done" | "canceled" | "refused" | "unknown";
  text: string;
  reason?: string | null;
}

// How a confirmation the handler answered went, from the app's own record of
// what it carried out: done only when the app says so, never on an answer of
// Confirm alone, and not known when the turn ended with nothing recorded.
export function outcomeOf(turn: CopilotTurn): Outcome {
  if (turn.confirmation_answer === "cancel")
    return { tone: "canceled", text: CANCELED, reason: turn.canceled_because };
  const result = turn.confirmation_result;
  if (result?.status === "done") return { tone: "done", text: result.text };
  if (result?.status === "refused")
    return { tone: "refused", text: NOT_DONE, reason: result.text };
  if (result) return { tone: "unknown", text: NOT_KNOWN, reason: result.text };
  if (turn.status === "working") return { tone: "pending", text: CARRYING_OUT };
  return { tone: "unknown", text: NOT_KNOWN, reason: MAY_HAVE_HAPPENED };
}
