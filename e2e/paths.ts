// The backend's paths to a run, a round and an intake turn, shared by the
// tests' requests and the stand-in for the agent.
export const runPath = (runId: string) => `/api/runs/${runId}`;
export const roundPath = (roundId: string) => `/api/rounds/${roundId}`;
export const intakeTurnPath = (chatId: string, turnId: string) =>
  `/api/intake/chats/${chatId}/turns/${turnId}`;
