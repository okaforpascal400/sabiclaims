import { cleanup } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { showClaim, step } from "./claimTesting";
import { claim, panel } from "./testing";

// A decision the decision check referred, because its reason disagreed with
// it: the claim's steps keep what the claim agent decided, for the handler.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the decision check's referral as a step of its own", async () => {
  const kept =
    'The claim agent decided to approve $286.00, but its reason says "the claim is not payable". Referred to a handler and not paid.';
  showClaim(claim, [
    step(1, "message", "Recorded the decision."),
    step(2, "decision_check", kept),
  ]);
  const [list] = (await panel("Agent at work")).getAllByRole("list");
  const items = Array.from(list.children);
  expect(items[1].querySelector("svg.lucide-shield-alert")).not.toBeNull();
  expect(items[1].textContent).toContain(`Decision check ${kept}`);
});
