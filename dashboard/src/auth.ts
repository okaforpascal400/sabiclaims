import { createClient } from "@supabase/supabase-js";
import {
  type DemoPass,
  currentPass,
  dropPass,
  followPass,
  savePass,
} from "./demoPass";

// The dashboard's only way to Supabase Auth. The project's address and its
// publishable key are meant to be public, and supabase-js keeps the session
// in the browser and refreshes its access token.
const supabase = createClient(
  import.meta.env.VITE_SUPABASE_URL,
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY,
);

export const WRONG_PASSWORD = "The email or password is wrong.";

// Signs a handler in, in place of any demo pass, or throws Supabase's reason for
// refusing.
export async function signIn(email: string, password: string): Promise<void> {
  dropPass();
  const { error } = await supabase.auth.signInWithPassword({ email, password });
  if (error)
    throw new Error(
      error.code === "invalid_credentials" ? WRONG_PASSWORD : error.message,
    );
}

// Signs this browser in with a demo pass the backend issued, as the view-only
// guest, in place of whoever was signed in here.
// The pass is saved first, so a page following the sign-in never sees no one.
export async function takeDemoPass(pass: DemoPass): Promise<void> {
  savePass(pass);
  await supabase.auth.signOut({ scope: "local" });
}

// Signs the handler, or the demo's visitor, out of this browser only.
export async function signOut(): Promise<void> {
  dropPass();
  await supabase.auth.signOut({ scope: "local" });
}

// The demo pass while it lasts, or else the session's access token, or nothing
// when no one is signed in.
export async function accessToken(): Promise<string | undefined> {
  const pass = currentPass();
  if (pass) return pass;
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token;
}

// A sign-in lasts an hour; one with less than this left is renewed before the
// Copilot is given it, so it lasts the Copilot's turn.
export const RENEW_WITHIN_SECONDS = 20 * 60;

// The session's access token, renewed first when it has less than
// RENEW_WITHIN_SECONDS left, or nothing when no one is signed in.
export async function freshAccessToken(): Promise<string | undefined> {
  const pass = currentPass();
  if (pass) return pass;
  const { data } = await supabase.auth.getSession();
  const session = data.session;
  if (!session) return undefined;
  const left = (session.expires_at ?? 0) - Date.now() / 1000;
  if (left >= RENEW_WITHIN_SECONDS) return session.access_token;
  const { data: renewed, error } = await supabase.auth.refreshSession();
  if (error) throw new Error(error.message);
  return renewed.session?.access_token;
}

// Tells the callback whether a handler, or a visitor with a demo pass, is signed
// in, at once and again on each sign-in and sign-out and when a pass expires,
// until the function it returns is called.
export function followSession(
  callback: (signedIn: boolean) => void,
): () => void {
  let session = false;
  const tell = () => {
    callback(session || currentPass() !== undefined);
  };
  const { data } = supabase.auth.onAuthStateChange((_event, changed) => {
    session = changed !== null;
    tell();
  });
  const stopFollowingPass = followPass(tell);
  return () => {
    data.subscription.unsubscribe();
    stopFollowingPass();
  };
}
