import { freshAccessToken } from "./auth";
import type {
  ConfirmationAnswer,
  Conversation,
  ConversationSummary,
  DemoCopilot,
} from "./conversation";
import { request, send } from "./connection";

// The Copilot's part of the backend's API: a handler's conversations with it, and a
// visitor's with the demo's.

// What the Copilot is asked to work on, with a sign-in that won't run out first.
const askTheCopilot = (path: string, body: object) =>
  send<Conversation>("POST", path, body, freshAccessToken);

const CONVERSATIONS = "/api/copilot/conversations";
// A visitor to the demo writes to the demo's own Copilot.
const DEMO_COPILOT = "/api/demo/copilot";
const DEMO_CONVERSATIONS = `${DEMO_COPILOT}/conversations`;
const conversationPath = (conversationId: string) =>
  `${CONVERSATIONS}/${encodeURIComponent(conversationId)}`;

export const copilotApi = {
  listConversations: () => request<ConversationSummary[]>(CONVERSATIONS),
  getConversation: (conversationId: string) =>
    request<Conversation>(conversationPath(conversationId)),
  getDemoCopilot: () => request<DemoCopilot>(DEMO_COPILOT),
  startDemoConversation: (message: string) =>
    askTheCopilot(DEMO_CONVERSATIONS, { message }),
  sendDemoMessage: (conversationId: string, message: string) =>
    askTheCopilot(
      `${DEMO_CONVERSATIONS}/${encodeURIComponent(conversationId)}/messages`,
      { message },
    ),
  startConversation: (message: string) =>
    askTheCopilot(CONVERSATIONS, { message }),
  sendMessage: (conversationId: string, message: string) =>
    askTheCopilot(`${conversationPath(conversationId)}/messages`, { message }),
  answerConfirmation: (
    conversationId: string,
    turnId: string,
    answer: ConfirmationAnswer,
    // A message to a customer as the handler left it on its card.
    text: string | null = null,
  ) =>
    askTheCopilot(`${conversationPath(conversationId)}/confirmation`, {
      turn_id: turnId,
      answer,
      text,
    }),
};
