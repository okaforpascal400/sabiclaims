import { FileText, Mic, ShieldAlert } from "lucide-react";
import type { Chat, ChatMessage, ReadDocument } from "../chat";
import { chatName, label, time } from "../format";
import { Photo } from "./Photo";
import { StateMessage } from "./StateMessage";

// A chat as the team sees it, oldest first: the customer's messages on one side
// and ours on the other, each photo beside the document read from it, each
// voice note with its transcript, each message the check flagged marked, and
// the template any update went as.
export function ChatView({ chat }: Readonly<{ chat: Chat }>) {
  if (chat.messages.length === 0)
    return <StateMessage empty="No messages yet." />;
  const customer = chatName(chat);
  return (
    <ol className="chat">
      {chat.messages.map((message) => (
        <li
          key={message.message_id}
          className={`bubble bubble-${message.direction}${flagged(message) ? " flagged" : ""}`}
        >
          <p className="bubble-from small muted">
            {senderOf(message, customer)} at {time(message.created_at)}
          </p>
          <MessageParts chatId={chat.chat_id} message={message} />
        </li>
      ))}
    </ol>
  );
}

function senderOf(message: ChatMessage, customer: string): string {
  if (message.direction === "in") return customer;
  return message.kind === "handler_reply"
    ? "UnderCover, from a handler"
    : "UnderCover";
}

function flagged(message: ChatMessage): boolean {
  return message.screening?.instructions_found === true;
}

function MessageParts({
  chatId,
  message,
}: Readonly<{ chatId: string | null; message: ChatMessage }>) {
  return (
    <>
      {flagged(message) && (
        <p className="flag">
          <span className="chip flagged-chip">
            <ShieldAlert aria-hidden="true" />
            Flagged by the check
          </span>{" "}
          {message.screening?.reason}
        </p>
      )}
      {message.kind === "photo" && chatId ? (
        <div className="bubble-media">
          <Photo chatId={chatId} messageId={message.message_id} />
          {message.document && <ReadFrom document={message.document} />}
        </div>
      ) : (
        message.document && <ReadFrom document={message.document} />
      )}
      {message.kind === "document" && (
        <p className="small muted">
          <FileText aria-hidden="true" className="inline-icon" /> PDF{" "}
          {message.media?.filename}
        </p>
      )}
      {message.kind === "voice" && <VoiceNote message={message} />}
      {message.text && (
        <p className="bubble-text">
          {message.kind === "button" ? `Pressed ${message.text}` : message.text}
        </p>
      )}
      <ReplyButtons buttons={message.buttons} />
      {message.template && (
        <p className="small muted">
          Sent as the template <span className="mono">{message.template}</span>,
          outside WhatsApp's 24 hours
        </p>
      )}
    </>
  );
}

// The reply buttons we sent under a message, as the customer saw them.
export function ReplyButtons({ buttons }: Readonly<{ buttons: string[] }>) {
  if (buttons.length === 0) return null;
  return (
    <p className="bubble-buttons">
      {buttons.map((button) => (
        <span className="chip reply-button" key={button}>
          {button}
        </span>
      ))}
    </p>
  );
}

function VoiceNote({ message }: Readonly<{ message: ChatMessage }>) {
  return (
    <div className="voice-note">
      <p className="small muted">
        <Mic aria-hidden="true" className="inline-icon" /> Voice note
      </p>
      {message.transcript ? (
        <blockquote className="transcript">{message.transcript}</blockquote>
      ) : (
        <p className="small muted">Not transcribed yet</p>
      )}
    </div>
  );
}

// What was read from a photo or a PDF, or why it couldn't be read.
function ReadFrom({ document }: Readonly<{ document: ReadDocument }>) {
  if (!document.readable)
    return (
      <div className="read-from">
        <p className="small muted">Couldn't be read</p>
        <p>{document.problem}</p>
      </div>
    );
  return (
    <div className="read-from">
      <p className="small muted">
        Read as{" "}
        {document.type ? label(document.type).toLowerCase() : "a document"}
      </p>
      <h3>{document.name}</h3>
      <p className="read-content">{document.content}</p>
    </div>
  );
}
