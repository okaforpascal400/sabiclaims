import { Navigate, Outlet, Route, Routes } from "react-router";
import { PageFrame } from "./components/PageFrame";
import { RequireHandler } from "./components/RequireHandler";
import { StateMessage } from "./components/StateMessage";
import { ChatPage } from "./pages/ChatPage";
import { ClaimPage } from "./pages/ClaimPage";
import { ConfigurationPage } from "./pages/ConfigurationPage";
import { DemoPage } from "./pages/DemoPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { ImprovementPage } from "./pages/ImprovementPage";
import { QueuePage } from "./pages/QueuePage";
import { RecipePage } from "./pages/RecipePage";
import { ScoreboardPage } from "./pages/ScoreboardPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SignInPage } from "./pages/SignInPage";
import { SimulatorPage } from "./pages/SimulatorPage";
import { VersionPage } from "./pages/VersionPage";
import { WhatsAppPage } from "./pages/WhatsAppPage";
import {
  CHAT_PAGE,
  CLAIM_PAGE,
  CONFIGURATION,
  DEMO,
  EVALUATION_PAGE,
  IMPROVEMENT,
  INSTRUCTIONS,
  QUEUE,
  RECIPE_PAGE,
  SCOREBOARD,
  SETTINGS,
  SIGN_IN,
  SIMULATOR,
  VERSION_PAGE,
  WHATSAPP,
} from "./paths";

export function App() {
  return (
    <Routes>
      <Route path={SIGN_IN} element={<SignInPage />} />
      <Route path={DEMO} element={<DemoPage />} />
      <Route
        element={
          <RequireHandler>
            <PageFrame>
              <Outlet />
            </PageFrame>
          </RequireHandler>
        }
      >
        <Route path={QUEUE} element={<QueuePage />} />
        <Route path={CLAIM_PAGE} element={<ClaimPage />} />
        <Route path={WHATSAPP} element={<WhatsAppPage />} />
        <Route path={CHAT_PAGE} element={<ChatPage />} />
        <Route path={SIMULATOR} element={<SimulatorPage />} />
        <Route path={SCOREBOARD} element={<ScoreboardPage />} />
        <Route path={EVALUATION_PAGE} element={<EvaluationPage />} />
        <Route path={IMPROVEMENT} element={<ImprovementPage />} />
        <Route path={RECIPE_PAGE} element={<RecipePage />} />
        <Route path={CONFIGURATION} element={<ConfigurationPage />} />
        <Route path={VERSION_PAGE} element={<VersionPage />} />
        <Route path={SETTINGS} element={<SettingsPage />} />
        <Route
          path={INSTRUCTIONS}
          element={<Navigate to={CONFIGURATION} replace />}
        />
        <Route
          path="*"
          element={
            <StateMessage empty="Page not found. Choose a page from the header." />
          }
        />
      </Route>
    </Routes>
  );
}
