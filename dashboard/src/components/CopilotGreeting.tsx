import { Sparkles } from "lucide-react";
import {
  DEMO_GREETING,
  DEMO_QUESTIONS,
  GREETING,
  SUGGESTED_QUESTIONS,
} from "../copilot";

// What an empty conversation shows: a greeting by the handler's first name, and
// a few questions to start from, each sent with a click. A visitor to the demo has
// no name to greet, and is promised only what the demo's Copilot does.
export function CopilotGreeting({
  name,
  visitor,
  onAsk,
  disabled,
}: Readonly<{
  name: string;
  visitor: boolean;
  onAsk: (question: string) => void;
  disabled: boolean;
}>) {
  const [first] = name.split(" ");
  return (
    <div className="greeting">
      <p className="greeting-hello">
        {visitor ? "Hello." : `Hello, ${first}.`}
      </p>
      <p className="greeting-lead">{visitor ? DEMO_GREETING : GREETING}</p>
      <ul className="suggestions" aria-label="Questions to ask">
        {(visitor ? DEMO_QUESTIONS : SUGGESTED_QUESTIONS).map((question) => (
          <li key={question}>
            <button
              type="button"
              className="suggestion"
              disabled={disabled}
              onClick={() => {
                onAsk(question);
              }}
            >
              <Sparkles aria-hidden />
              <span>{question}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
