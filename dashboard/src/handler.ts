import { createContext, use, useEffect, useState } from "react";
import type { Location } from "react-router";
import { followSession } from "./auth";

// A claims handler, as the backend says who is signed in. A view-only handler,
// the live site's demo login, may look at everything but change nothing.
export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  email: string;
  can_approve_over_limit: boolean;
  view_only: boolean;
}

// The demo login's session, which the backend signs in for, so the guest's
// password never reaches the browser.
export interface DemoSession {
  access_token: string;
  refresh_token: string;
}

// The handler signed in, which RequireHandler provides to the pages it guards.
export const HandlerContext = createContext<Handler | undefined>(undefined);

// Where the sign-in page sends a handler once they have signed in.
export interface SignInState {
  from?: Location;
}

// The handler signed in, for the pages inside RequireHandler.
export function useHandler(): Handler {
  const handler = use(HandlerContext);
  if (!handler) throw new Error("This page needs a signed-in handler");
  return handler;
}

// Whether a handler is signed in, or undefined until Supabase has said.
export function useSignedIn(): boolean | undefined {
  const [signedIn, setSignedIn] = useState<boolean>();
  useEffect(() => followSession(setSignedIn), []);
  return signedIn;
}
