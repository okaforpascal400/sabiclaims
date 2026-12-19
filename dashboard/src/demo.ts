import { api } from "./api";
import { takeDemoPass } from "./auth";

// Signs this browser in as the Guest Reviewer, the view-only demo login, with a
// pass the backend issues for a few hours, and no Supabase session.
export async function viewTheDemo(): Promise<void> {
  await takeDemoPass(await api.issueDemoPass());
}
