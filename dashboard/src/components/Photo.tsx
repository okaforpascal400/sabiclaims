import { useCallback } from "react";
import { asDataUrl } from "../files";
import { useLoad } from "../useLoad";
import { api } from "../api";

// A photo a customer sent in a chat, loaded once, or why it can't be shown, such
// as a photo WhatsApp no longer has.
export function Photo({
  chatId,
  messageId,
}: Readonly<{ chatId: string; messageId: number }>) {
  const load = useCallback(
    () => api.getChatMedia(chatId, messageId).then(asDataUrl),
    [chatId, messageId],
  );
  const { data, error } = useLoad(load);
  if (error)
    return (
      <p className="small muted">The photo can't be shown: {error.message}</p>
    );
  if (!data)
    return (
      <p className="small muted" role="status">
        Loading the photo...
      </p>
    );
  return <img className="chat-photo" src={data} alt="What the customer sent" />;
}
