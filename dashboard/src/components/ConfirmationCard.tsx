import {
  Ban,
  CircleCheck,
  CircleHelp,
  CircleX,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import type { ReactNode } from "react";
import { type Outcome, PROPOSALS, outcomeOf } from "../copilot";
import type {
  Confirmation,
  ConfirmationAnswer,
  CopilotTurn,
} from "../conversation";
import { ClaimLink } from "./ClaimLink";
import { FormError } from "./FormError";

const ICONS: Record<Outcome["tone"], ReactNode> = {
  pending: <LoaderCircle className="spin" aria-hidden />,
  done: <CircleCheck aria-hidden />,
  canceled: <Ban aria-hidden />,
  refused: <CircleX aria-hidden />,
  unknown: <CircleHelp aria-hidden />,
};

// The card an action the Copilot proposed waits on: what it will do and the
// facts, all from our records, with Confirm and Cancel, which answer this
// turn's card and no other. Once answered, it shows how the action went.
export function ConfirmationCard({
  turn,
  confirmation,
  onAnswer,
  answering,
  error,
}: Readonly<{
  turn: CopilotTurn;
  confirmation: Confirmation;
  onAnswer: (turnId: string, answer: ConfirmationAnswer) => void;
  answering: boolean;
  error?: string;
}>) {
  const waiting = turn.status === "waiting_for_confirmation";
  const outcome = waiting ? undefined : outcomeOf(turn);
  const { ask, name } = PROPOSALS[confirmation.action];
  return (
    <section
      className={`confirmation${waiting ? " waiting" : ""}`}
      aria-label={`Confirm: ${name}`}
    >
      <p className="confirmation-title">
        <ShieldCheck aria-hidden />
        {waiting ? ask : name}
      </p>
      <Facts confirmation={confirmation} />
      {confirmation.text && (
        <blockquote className="confirmation-text">
          {confirmation.text}
        </blockquote>
      )}
      {waiting && (
        <div className="confirmation-buttons">
          <button
            type="button"
            className="button"
            disabled={answering}
            onClick={() => {
              onAnswer(turn.turn_id, "confirm");
            }}
          >
            Confirm
          </button>
          <button
            type="button"
            className="button quiet"
            disabled={answering}
            onClick={() => {
              onAnswer(turn.turn_id, "cancel");
            }}
          >
            Cancel
          </button>
        </div>
      )}
      {error && <FormError>{error}</FormError>}
      {outcome && (
        <p className={`confirmation-outcome ${outcome.tone}`} role="status">
          {ICONS[outcome.tone]}
          <span>
            <strong>{outcome.text}</strong>
            {outcome.reason && <span className="muted"> {outcome.reason}</span>}
          </span>
        </p>
      )}
    </section>
  );
}

// The claim the action is about, if any, and the facts the app gave, an amount
// to pay the largest.
function Facts({ confirmation }: Readonly<{ confirmation: Confirmation }>) {
  const { claim_id: claimId, facts } = confirmation;
  return (
    <dl className="confirmation-facts">
      {claimId && (
        <div>
          <dt>Claim</dt>
          <dd>
            <ClaimLink claimId={claimId} />
          </dd>
        </div>
      )}
      {facts.map(({ label, value }) => (
        <div
          key={label}
          className={label === "Amount" ? "confirmation-amount" : undefined}
        >
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
