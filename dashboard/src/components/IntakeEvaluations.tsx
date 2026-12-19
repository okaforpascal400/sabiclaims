import { api } from "../api";
import type { IntakeEvaluation } from "../chat";
import { dateTime, duration, modelCost, percent } from "../format";
import { useAction } from "../useAction";
import { REFRESH_MS, useLoad } from "../useLoad";
import { RunChip } from "./Chips";
import { FormError } from "./FormError";
import { StateMessage } from "./StateMessage";
import { UnlessViewOnly } from "./ViewOnly";

// The intake evaluations, newest first: a handler starts one, which plays each
// scripted customer in data/whatsapp/scenarios.json to the intake agent, and
// sees each scenario's marks, what it missed, its cost and time, and how often
// the check flagged the customers' ordinary messages.
export function IntakeEvaluations() {
  const {
    data: evaluations,
    error,
    reload,
  } = useLoad(api.listIntakeEvaluations, REFRESH_MS);
  const start = useAction(api.startIntakeEvaluation);
  return (
    <section className="panel" aria-labelledby="intake-evaluations-title">
      <h2 id="intake-evaluations-title">Intake evaluations</h2>
      <p className="muted">
        Each plays our scripted customers to the intake agent and scores, in
        code, the claim it makes of each chat.
      </p>
      <UnlessViewOnly>
        <div className="intake-start">
          <button
            type="button"
            className="button"
            disabled={start.sending}
            onClick={() => {
              void start.run().then((started) => {
                if (started) reload();
              });
            }}
          >
            Start an intake evaluation
          </button>
        </div>
        {start.error && <FormError>{start.error}</FormError>}
      </UnlessViewOnly>
      {!evaluations && <StateMessage error={error} />}
      {evaluations?.length === 0 && (
        <StateMessage empty="No intake evaluations yet. Start one to score the intake agent." />
      )}
      {evaluations?.map((evaluation) => (
        <EvaluationResults
          evaluation={evaluation}
          key={evaluation.evaluation_id}
        />
      ))}
    </section>
  );
}

function EvaluationResults({
  evaluation,
}: Readonly<{ evaluation: IntakeEvaluation }>) {
  const checked = evaluation.results.reduce(
    (sum, result) => sum + result.ordinary_checked,
    0,
  );
  const flagged = evaluation.results.reduce(
    (sum, result) => sum + result.ordinary_flagged,
    0,
  );
  return (
    <article
      className="intake-evaluation"
      aria-label={`Intake evaluation started ${dateTime(evaluation.started_at)}`}
    >
      <p className="decision-line">
        <RunChip status={evaluation.status} />
        <span>Started {dateTime(evaluation.started_at)}</span>
      </p>
      {evaluation.stopped_because && (
        <p className="small">Stopped: {evaluation.stopped_because}</p>
      )}
      <p className="small muted">
        The check flagged {flagged} of the customers' {checked} ordinary
        messages{checked > 0 && ` (${percent(flagged / checked)})`}.
      </p>
      {evaluation.results.length > 0 && (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Scenario</th>
                <th className="num">Marks</th>
                <th>Missed</th>
                <th className="num">Cost</th>
                <th className="num">Time</th>
              </tr>
            </thead>
            <tbody>
              {evaluation.results.map((result) => {
                const missed = result.marks.filter((mark) => !mark.passed);
                return (
                  <tr key={result.scenario_id}>
                    <td>
                      <span className="mono">{result.scenario_id}</span>{" "}
                      {result.title}
                    </td>
                    <td className="num mono">
                      {result.marks.length - missed.length} of{" "}
                      {result.marks.length}
                    </td>
                    <td>
                      {missed.length === 0
                        ? "Nothing"
                        : missed.map((mark) => mark.name).join("; ")}
                    </td>
                    <td className="num mono">{modelCost(result.cost)}</td>
                    <td className="num mono">{duration(result.seconds)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}
