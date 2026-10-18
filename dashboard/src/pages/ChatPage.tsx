import { useCallback } from "react";
import { Link, useParams } from "react-router";
import { ChatView } from "../components/ChatView";
import { ChatStatusChip, SimulatedChip } from "../components/Chips";
import { ClaimLink } from "../components/ClaimLink";
import { PageHeader } from "../components/PageHeader";
import { StateMessage } from "../components/StateMessage";
import { chatName } from "../format";
import { WHATSAPP } from "../paths";
import { REFRESH_MS, useLoad } from "../useLoad";
import { api } from "../api";

// One chat with every message either way, for a draft the customer hasn't
// submitted yet, or a link to the claim it became.
export function ChatPage() {
  const { chatId = "" } = useParams();
  const load = useCallback(() => api.getChat(chatId), [chatId]);
  const { data: chat, error } = useLoad(load, REFRESH_MS);
  const eyebrow = (
    <>
      <Link to={WHATSAPP}>WhatsApp</Link>{" "}
      <span className="mono">/ {chatId}</span>
    </>
  );
  if (!chat)
    return (
      <>
        <PageHeader eyebrow={eyebrow} title="Chat" />
        <StateMessage
          error={error}
          notFound="Chat not found. Choose one on the WhatsApp page."
        />
      </>
    );
  return (
    <>
      <PageHeader
        eyebrow={eyebrow}
        title={chatName(chat)}
        status={
          <>
            <ChatStatusChip status={chat.status} />
            {chat.simulated && <SimulatedChip />}
          </>
        }
        lead={
          chat.claim_id ? (
            <>
              Submitted as <ClaimLink claimId={chat.claim_id} />
            </>
          ) : (
            "Not submitted as a claim yet"
          )
        }
      />
      <section className="panel" aria-labelledby="chat-title">
        <h2 id="chat-title">Messages</h2>
        <ChatView chat={chat} />
      </section>
    </>
  );
}
