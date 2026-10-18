import { FileText, Mic, Paperclip, SendHorizontal } from "lucide-react";
import { type ChangeEvent, useCallback, useState } from "react";
import {
  type Chat,
  type ChatMessage,
  type SimulatorCustomer,
  waitingButtons,
} from "../chat";
import { base64Of } from "../files";
import { time } from "../format";
import { useAction } from "../useAction";
import { REFRESH_MS, useLoad } from "../useLoad";
import { ReplyButtons } from "./ChatView";
import { FormError } from "./FormError";
import { Photo } from "./Photo";
import { StateMessage } from "./StateMessage";
import { api } from "../api";

// A phone as the customer playing it sees their chat with us: their messages on
// the right, ours on the left, a box to type in, a photo from the scenarios or
// their own file to send, and the summary's buttons while a summary waits. It
// asks for the chat again every few seconds, as replies come from the intake
// agent in their own time.
export function Phone({ customer }: Readonly<{ customer: SimulatorCustomer }>) {
  const number = customer.phone;
  const load = useCallback(() => api.getSimulatorChat(number), [number]);
  const { data: chat, error, show } = useLoad(load, REFRESH_MS);
  const action = useAction(async (send: () => Promise<Chat>) => {
    show(await send());
  });
  const [text, setText] = useState("");

  function sendText() {
    const message = text.trim();
    if (message === "") return;
    void action
      .run(() => api.sendSimulatedText(number, message))
      .then((sent) => {
        if (sent) setText("");
      });
  }

  // Gets the file and sends it as one action, so a file that can't be had
  // says why, as a send the app refuses does.
  function sendFile(file: () => Promise<Blob>, filename: string) {
    return action.run(async () => {
      const got = await file();
      return api.sendSimulatedMedia({
        number,
        mime_type: got.type || "application/octet-stream",
        filename,
        caption: null,
        content: await base64Of(got),
      });
    });
  }

  return (
    <section className="phone" aria-label={`${customer.name}'s phone`}>
      <header className="phone-bar">
        <p className="phone-title">UnderCover Travel Insurance</p>
        <p className="phone-number small">{number}</p>
      </header>
      <div className="phone-screen">
        {chat ? <PhoneMessages chat={chat} /> : <StateMessage error={error} />}
      </div>
      {chat && waitingButtons(chat).length > 0 && (
        <div
          className="phone-buttons"
          role="group"
          aria-label="The summary's buttons"
        >
          {waitingButtons(chat).map((button) => (
            <button
              key={button}
              type="button"
              className="button quiet"
              disabled={action.sending}
              onClick={() => {
                void action.run(() => api.pressSimulatedButton(number, button));
              }}
            >
              {button}
            </button>
          ))}
        </div>
      )}
      {action.error && <FormError>{action.error}</FormError>}
      <form
        className="message-field phone-compose"
        onSubmit={(event) => {
          event.preventDefault();
          sendText();
        }}
      >
        <input
          aria-label="Message"
          placeholder="Message"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
        <button
          type="submit"
          className="send"
          aria-label="Send"
          disabled={action.sending || text.trim() === ""}
        >
          <SendHorizontal aria-hidden="true" />
        </button>
      </form>
      <Attachments sending={action.sending} onSend={sendFile} />
    </section>
  );
}

// A photo from data/whatsapp/photos/, or the handler's own photo, PDF or voice
// note, to send as the customer.
function Attachments({
  sending,
  onSend,
}: Readonly<{
  sending: boolean;
  onSend: (file: () => Promise<Blob>, filename: string) => Promise<boolean>;
}>) {
  const { data: photos } = useLoad(api.listSimulatorPhotos);
  const [chosen, setChosen] = useState("");
  const photo = chosen === "" ? (photos?.[0] ?? "") : chosen;

  function sendOwn(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) void onSend(() => Promise.resolve(file), file.name);
  }

  return (
    <div className="phone-attach">
      <label className="small">
        Photo
        <select
          value={photo}
          onChange={(event) => {
            setChosen(event.target.value);
          }}
        >
          {photos?.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        className="button quiet"
        disabled={sending || photo === ""}
        onClick={() => {
          void onSend(() => api.getSimulatorPhoto(photo), photo);
        }}
      >
        <Paperclip aria-hidden="true" />
        Send photo
      </button>
      <label className="button quiet own-file">
        Your own file
        <input
          type="file"
          className="visually-hidden"
          accept="image/*,application/pdf,audio/*"
          disabled={sending}
          onChange={sendOwn}
        />
      </label>
    </div>
  );
}

function PhoneMessages({ chat }: Readonly<{ chat: Chat }>) {
  if (chat.messages.length === 0)
    return (
      <p className="phone-empty small">
        Write to UnderCover as {chat.customer_name ?? "this customer"} would.
      </p>
    );
  return (
    <ol className="phone-messages">
      {chat.messages.map((message) => (
        <li
          key={message.message_id}
          className={`phone-bubble ${message.direction === "in" ? "mine" : "theirs"}`}
        >
          <PhoneMessage chatId={chat.chat_id} message={message} />
          <p className="phone-time">{time(message.created_at)}</p>
        </li>
      ))}
    </ol>
  );
}

function PhoneMessage({
  chatId,
  message,
}: Readonly<{ chatId: string | null; message: ChatMessage }>) {
  return (
    <>
      {message.kind === "photo" && chatId && (
        <Photo chatId={chatId} messageId={message.message_id} />
      )}
      {message.kind === "document" && (
        <p>
          <FileText aria-hidden="true" className="inline-icon" />{" "}
          {message.media?.filename ?? "PDF"}
        </p>
      )}
      {message.kind === "voice" && (
        <p>
          <Mic aria-hidden="true" className="inline-icon" /> Voice note
        </p>
      )}
      {message.text && <p className="bubble-text">{message.text}</p>}
      <ReplyButtons buttons={message.buttons} />
    </>
  );
}
