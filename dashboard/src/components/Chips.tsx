import { MessageCircle } from "lucide-react";
import type {
  DecisionKind,
  RoundStatus,
  RunStatus,
  Status,
  Verdict,
  VersionStatus,
} from "../api";
import type { ChatStatus } from "../chat";
import {
  chatStatusLabels,
  decisionLabels,
  money,
  roundLabels,
  runLabels,
  statusLabels,
  verdictLabels,
  versionLabels,
} from "../format";

export function StatusChip({ status }: Readonly<{ status: Status }>) {
  return (
    <span className={`chip status-${status}`}>{statusLabels[status]}</span>
  );
}

export function DecisionChip({
  decision,
}: Readonly<{ decision: DecisionKind }>) {
  return (
    <span className={`chip decision-${decision}`}>
      {decisionLabels[decision]}
    </span>
  );
}

export function RunChip({ status }: Readonly<{ status: RunStatus }>) {
  return <span className={`chip run-${status}`}>{runLabels[status]}</span>;
}

export function VersionChip({ status }: Readonly<{ status: VersionStatus }>) {
  return (
    <span className={`chip version-${status}`}>{versionLabels[status]}</span>
  );
}

export function RoundChip({ status }: Readonly<{ status: RoundStatus }>) {
  return <span className={`chip round-${status}`}>{roundLabels[status]}</span>;
}

export function VerdictChip({ verdict }: Readonly<{ verdict: Verdict }>) {
  return (
    <span className={`chip verdict-${verdict}`}>{verdictLabels[verdict]}</span>
  );
}

export function ChatStatusChip({ status }: Readonly<{ status: ChatStatus }>) {
  return (
    <span className={`chip chat-${status}`}>{chatStatusLabels[status]}</span>
  );
}

// A claim that came in on a chat rather than from the queue's own data.
export function WhatsAppChip() {
  return (
    <span className="chip chip-whatsapp">
      <MessageCircle aria-hidden="true" />
      Came in on WhatsApp
    </span>
  );
}

// A chat in the phone simulator, which never reaches a real customer.
export function SimulatedChip() {
  return <span className="chip chip-simulated">Simulated</span>;
}

// A claim the customer answered after a referral, so it doesn't read as new.
export function ResubmittedChip() {
  return <span className="chip resubmitted">Resubmitted by customer</span>;
}

// Whether the agent's decision and payout match the handler's.
export function RightChip({ right }: Readonly<{ right: boolean }>) {
  return right ? (
    <span className="chip score-right">Right</span>
  ) : (
    <span className="chip score-miss">Miss</span>
  );
}

export function DecisionPayout({
  decision,
  payout,
}: Readonly<{ decision: DecisionKind; payout: number }>) {
  return (
    <>
      <DecisionChip decision={decision} />{" "}
      <span className="mono">{money(payout)}</span>
    </>
  );
}
