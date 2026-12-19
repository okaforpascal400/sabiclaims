import type { ReactNode } from "react";
import { useHandler } from "../handler";

export const VIEW_ONLY_NOTE = "Demo login: view only.";

// What a view-only handler, the live site's demo login, sees in place of an
// action: they may look at everything but change nothing, and the backend
// refuses them as well.
export function ViewOnlyNote() {
  return <p className="not-allowed">{VIEW_ONLY_NOTE}</p>;
}

// An action's controls, or the note for a view-only handler.
export function UnlessViewOnly({
  children,
}: Readonly<{ children: ReactNode }>) {
  const handler = useHandler();
  return handler.view_only ? <ViewOnlyNote /> : children;
}
