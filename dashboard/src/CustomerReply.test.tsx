import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { decidedAt, showClaim, step } from "./claimTesting";
import { claim, panel, renderAt, stubApi, summary } from "./testing";

// A referral the customer answered with a document on WhatsApp: the claim is
// marked as their reply, in the queue and on its page, with the step that says
// what they sent before the agent's new attempt.

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const answered = {
  ...claim,
  resubmitted_by_customer: true,
  sent_back_decisions: [
    {
      decision: "refer" as const,
      payout: 0,
      calculation: null,
      section: "14.2",
      reason: "We need the airline's letter confirming the cancellation.",
      decided_by: "UnderCover Agent",
      decided_at: decidedAt,
      manual_version: "2026-09",
      gateway_refusal: null,
      note: "The customer sent Northwind cancellation letter on WhatsApp, now in the claim's documents.",
      sent_back_by: "the customer on WhatsApp",
      sent_back_at: decidedAt,
    },
  ],
};

it("marks a claim the customer answered in the queue", async () => {
  stubApi({
    "GET /api/claims": [
      { ...summary, resubmitted_by_customer: true },
      { ...summary, claim_id: "CLM-1003", resubmitted_by_customer: false },
    ],
    "GET /api/dispatches/latest": null,
  });
  renderAt("/");
  const rows = await screen.findAllByRole("row");
  const [answeredRow, otherRow] = rows.slice(1);
  expect(within(answeredRow).getByText("Resubmitted by customer")).toBeTruthy();
  expect(within(otherRow).queryByText("Resubmitted by customer")).toBeNull();
});

it("shows the customer's document as a step before the new attempt", async () => {
  showClaim(answered, [
    step(1, "message", "Referred for the airline's letter."),
    step(
      2,
      "customer_document",
      "Customer sent a document on WhatsApp: Northwind cancellation letter",
    ),
    step(3, "screening", "No hidden instructions found."),
  ]);
  const [list] = (await panel("Agent at work")).getAllByRole("list");
  const items = Array.from(list.children);
  expect(items[1].querySelector("svg.lucide-message-circle")).not.toBeNull();
  expect(items[1].textContent).toContain(
    "Customer reply Customer sent a document on WhatsApp: Northwind cancellation letter",
  );
  expect(screen.getByText("Resubmitted by customer")).toBeTruthy();
  const sentBack = await panel("Decisions sent back");
  expect(
    sentBack.getByText(/^Answered by the customer on WhatsApp at/),
  ).toBeTruthy();
});
