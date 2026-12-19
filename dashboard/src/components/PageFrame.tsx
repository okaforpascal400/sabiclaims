import { type ReactNode, use } from "react";
import { copilotShown } from "../copilot";
import { HandlerContext } from "../handler";
import { Copilot } from "./Copilot";
import { Header } from "./Header";

// Every signed-in page's frame: the header, then the page beside the Copilot's
// sidebar, which opens over the page on a narrow window, unless the dashboard
// is built without the Copilot or the handler is the view-only demo login,
// whose every message to it would be refused. The page scrolls on its own, and its layouts
// answer to the width it has.
export function PageFrame({ children }: Readonly<{ children: ReactNode }>) {
  // The frame also holds the page while the handler loads, before there is one.
  const handler = use(HandlerContext);
  return (
    <div className="app">
      <Header />
      <div className="frame">
        <div className="page-area">
          <main className="page">{children}</main>
        </div>
        {copilotShown() && handler?.view_only !== true && <Copilot />}
      </div>
    </div>
  );
}
