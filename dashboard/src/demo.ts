import { api } from "./api";
import { takeSession } from "./auth";

// Signs this browser in as the Guest Reviewer, the view-only demo login: the
// backend signs in for it and hands over only the session.
export async function viewTheDemo(): Promise<void> {
  await takeSession(await api.startDemoSession());
}
