import { Link } from "react-router";
import { type ChatLine } from "../chat";
import { ChatStatusChip, SimulatedChip } from "../components/Chips";
import { ClaimLink } from "../components/ClaimLink";
import { IntakeEvaluations } from "../components/IntakeEvaluations";
import { PageHeader } from "../components/PageHeader";
import { StateMessage } from "../components/StateMessage";
import { chatName, dateTime } from "../format";
import { chatPage } from "../paths";
import { REFRESH_MS, useLoad } from "../useLoad";
import { api } from "../api";

// The chats with our customers on WhatsApp, the latest written first: who, where
// each stands, the draft or the claim it became, and when they last wrote; then
// the intake evaluations.
export function WhatsAppPage() {
  const { data: chats, error } = useLoad(api.listChats, REFRESH_MS);
  return (
    <>
      <PageHeader
        title="WhatsApp"
        lead="The chats with our customers on WhatsApp, the latest written first."
      />
      <section className="panel" aria-labelledby="chats-title">
        <h2 id="chats-title">Chats</h2>
        {!chats && <StateMessage error={error} />}
        {chats?.length === 0 && (
          <StateMessage empty="No chats yet. They appear here when a customer first writes." />
        )}
        {chats && chats.length > 0 && (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Status</th>
                  <th>Draft or claim</th>
                  <th>Last wrote</th>
                </tr>
              </thead>
              <tbody>
                {chats.map((chat) => (
                  <ChatRow chat={chat} key={chat.chat_id} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <IntakeEvaluations />
    </>
  );
}

function ChatRow({ chat }: Readonly<{ chat: ChatLine }>) {
  return (
    <tr>
      <td className="nowrap">
        <Link to={chatPage(chat.chat_id)}>{chatName(chat)}</Link>
        {chat.simulated && (
          <>
            {" "}
            <SimulatedChip />
          </>
        )}
      </td>
      <td>
        <ChatStatusChip status={chat.status} />
      </td>
      <td>
        {chat.claim_id ? (
          <ClaimLink claimId={chat.claim_id} />
        ) : (
          (chat.summary ?? <span className="muted">Nothing yet</span>)
        )}
      </td>
      <td className="nowrap">
        {chat.customer_wrote_at ? dateTime(chat.customer_wrote_at) : "Never"}
      </td>
    </tr>
  );
}
