import type { Source } from "./sources";

// The Copilot's conversations, each turn and its cards.
export type TurnStatus =
  | "working"
  | "waiting_for_confirmation"
  | "done"
  | "failed"
  // A turn still working long after it started, which the app reads as stopped.
  | "stopped";
export type CardKind =
  "claims" | "customers" | "context" | "work" | "memory" | "action";
export type CardStatus = "working" | "done" | "refused" | "failed";
export type ConfirmationAnswer = "confirm" | "cancel";

// What the Copilot may propose. Nothing happens until the handler confirms it.
export type ProposedAction =
  | "sign_off_claim"
  | "send_back_claim"
  | "start_dispatch"
  | "start_evaluation"
  | "check_success_criteria"
  | "change_settings"
  | "reply_to_customer";

// An action waiting for the handler's confirmation, from the app's records.
export interface Confirmation {
  action: ProposedAction;
  claim_id: string | null;
  facts: { label: string; value: string }[];
  // A held decision's reason, or the whole note or message to send.
  text: string | null;
}

// What came of an action the handler confirmed, as the app carried it out.
export interface ActionResult {
  status: "done" | "refused" | "unknown";
  text: string;
  run_id: string | null;
}

// A card: one tool the Copilot called, what was asked and what came back.
export interface CopilotStep {
  step_id: number;
  tool: string;
  kind: CardKind;
  // The tool's main input, such as CLM-1012.
  input: string;
  asked: string;
  status: CardStatus;
  answer: string | null;
  reason: string | null;
  sources: Source[];
  started_at: string;
  finished_at: string | null;
  // So far, while it works.
  seconds: number;
}

export interface CopilotTurn {
  turn_id: string;
  number: number;
  message: string;
  status: TurnStatus;
  started_at: string;
  paused_at: string | null;
  answered_at: string | null;
  finished_at: string | null;
  // Once it has finished, leaving out the wait for the handler.
  seconds: number | null;
  answer: string | null;
  model_calls: number | null;
  cost: number | null;
  failure: string | null;
  confirmation: Confirmation | null;
  confirmation_answer: ConfirmationAnswer | null;
  confirmation_result: ActionResult | null;
  canceled_because: string | null;
  // When the demo's Copilot started work on a visitor's message, and null before
  // then and for a handler's.
  taken_at: string | null;
  steps: CopilotStep[];
}

// The demo's Copilot as a visitor may use it: whether there is one, how many more
// messages they may send, and the longest it takes.
export interface DemoCopilot {
  on: boolean;
  messages_left: number;
  message_length: number;
}

export interface ConversationSummary {
  conversation_id: string;
  // The first message.
  title: string;
  created_at: string;
}

export interface Conversation extends ConversationSummary {
  turns: CopilotTurn[];
}

// The conversation's latest turn, if it has one.
export function latestTurn(
  conversation?: Conversation | null,
): CopilotTurn | undefined {
  return conversation?.turns.at(-1);
}

// Whether the Copilot is working on the conversation's latest turn, which is
// what the sidebar keeps asking about.
export function stillWorking(conversation?: Conversation | null): boolean {
  return latestTurn(conversation)?.status === "working";
}
