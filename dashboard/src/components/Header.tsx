import { use } from "react";
import { Link, NavLink, useMatch } from "react-router";
import { HandlerContext } from "../handler";
import {
  CHAT_PAGE,
  CLAIM_PAGE,
  CONFIGURATION,
  IMPROVEMENT,
  QUEUE,
  SCOREBOARD,
  SIMULATOR,
  WHATSAPP,
} from "../paths";
import { useLoad } from "../useLoad";
import { AccountMenu } from "./AccountMenu";
import { Brand } from "./Brand";
import { api } from "../api";

// The band across the top of every signed-in page: the brand, the main nav,
// with the phone simulator while WhatsApp isn't set up, and the handler signed
// in with their menu once they have loaded.
export function Header() {
  const handler = use(HandlerContext);
  // A claim's page belongs to the queue.
  const queuePage = useMatch(QUEUE);
  const claimPage = useMatch(CLAIM_PAGE);
  const onQueue = queuePage !== null || claimPage !== null;
  // A chat's page belongs to the WhatsApp page.
  const whatsAppPage = useMatch(WHATSAPP);
  const chatPage = useMatch(CHAT_PAGE);
  const onWhatsApp = whatsAppPage !== null || chatPage !== null;
  const { data: mode } = useLoad(api.getWhatsAppMode);
  return (
    <header className="header">
      <div className="header-bar">
        <Link to={QUEUE} className="brand">
          <Brand />
        </Link>
        <nav className="nav" aria-label="Main">
          <Link
            to={QUEUE}
            className={onQueue ? "active" : undefined}
            aria-current={onQueue ? "page" : undefined}
          >
            Queue
          </Link>
          <Link
            to={WHATSAPP}
            className={onWhatsApp ? "active" : undefined}
            aria-current={onWhatsApp ? "page" : undefined}
          >
            WhatsApp
          </Link>
          {mode?.simulator && <NavLink to={SIMULATOR}>Simulator</NavLink>}
          <NavLink to={SCOREBOARD}>Scoreboard</NavLink>
          <NavLink to={IMPROVEMENT}>Improvement</NavLink>
          <NavLink to={CONFIGURATION}>Configuration</NavLink>
        </nav>
        {handler && (
          <div className="who" role="group" aria-label="Signed in">
            <p className="who-text">
              <span className="who-name">{handler.name}</span>
              <span className="who-role">{handler.role}</span>
            </p>
            <AccountMenu />
          </div>
        )}
      </div>
    </header>
  );
}
