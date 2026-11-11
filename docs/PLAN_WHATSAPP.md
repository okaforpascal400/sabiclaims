# Plan: claims on WhatsApp

This plan builds `docs/WHATSAPP.md` on top of the product as `docs/STATUS.md` describes it: the claim agent, the dispatcher, the improver and the Copilot, all built. It has six phases. Each phase leaves `npm run check` green and is committed before the next one starts. The live checks come last, after one `npm run seed`.

When it's done, a customer can make a claim on WhatsApp, or in the phone simulator when no Meta account is set up. The UnderCover Intake Agent confirms who they are, collects the claim, reads their photos and voice notes, and asks before it submits. The claim lands in the queue as an ordinary waiting claim, which the claim agent works as it works every other. The customer hears about the decision on WhatsApp, and can answer a document request in the same chat. Handlers see the chats on a WhatsApp page and beside each claim, and the Copilot can answer questions about them. An intake evaluation scores the intake agent against the scripted customers in `data/whatsapp/scenarios.json`.

## The brief's sidenote

The brief asks that this be included as written:

> For consistency with the rest of the product, please build the intake agent the way the course has built its agents. Its loop is a LangGraph `StateGraph` written by hand: a node that calls the model, LangGraph's `ToolNode`, and the loop between them, with a `PostgresSaver` checkpointer on the chat's thread, as the claim agent's graph and the Copilot's are. Please don't use LangChain's `create_agent` for it. The pause before a claim is submitted is an `interrupt()` in a node of its own, resumed with `Command(resume=...)`, as the Copilot's confirmation is. Who the customer is reaches the graph and its tools in the graph's context (`context_schema`, read through `ToolRuntime`), never from the model and never in the config. It is synchronous throughout, as the claim agent is. Reuse the claim agent's code for OpenRouter, checkpoints and the check for hidden instructions where it fits.

The design below follows it. The graph is hand-written like `agent/copilot/graph.py`. The customer and the chat reach the tools in `IntakeContext`. The model comes from `agent/openrouter.py`, the checkpoints from `agent/checkpoints.py`, and the check from `agent/screening.py`.

## The models

These were checked against OpenRouter's model list (`/api/v1/models`) on October 17, 2026.

| Job | Model | Takes | Price per million tokens |
|---|---|---|---|
| The conversation | `openai/gpt-6-luna` at `low` | text, image, file | $0.10 in, $0.50 out |
| Reading photos and PDFs | `openai/gpt-6-luna` at `low` | text, image, file | $0.10 in, $0.50 out (images count as input tokens) |
| Transcribing voice notes | `google/gemini-3.5-flash-lite` at `minimal` (proposed) | text, image, file, audio, video | $0.30 in, $0.30 audio in, $2.50 out |
| The check for hidden instructions | `openai/gpt-6-luna` at `none`, as today, from `get_screening` | | as above |

- **GPT-6 Luna can read images.** Its input modalities are `text`, `image` and `file`, so it reads photos and PDFs as the brief asks. No other model is needed for photos. A phone photo comes to about 1,000 to 1,500 input tokens, about $0.0002 a photo. [ASSUMPTION] The token count is an estimate; the live run reports the real cost.
- **GPT-6 Luna can't take audio.** For voice notes I propose `google/gemini-3.5-flash-lite`. It takes `audio`, and it's already in `data/models.json`, so the team has used it. At Gemini's usual 32 audio tokens a second, a 30-second voice note is about 1,000 audio tokens plus a short transcript out: about $0.0003 in and $0.0003 out, so **about $0.0006 a voice note**. [ASSUMPTION] The 32 tokens a second is Google's published rate for Gemini, not something OpenRouter states. Cheaper options that also take audio:
  - `google/gemini-2.5-flash-lite`: $0.10 in, $0.30 audio, $0.40 out, about $0.0003 a note, but an older model.
  - `openai/gpt-audio-mini`: $0.60 in, $0.60 audio, $2.40 out.
- **How audio is sent.** OpenRouter takes audio only as a base64 `input_audio` part in chat completions, with no separate transcription endpoint. Its list of formats includes `ogg`, described as OGG Vorbis. WhatsApp voice notes are OGG with the **Opus** codec. Gemini reads OGG Opus natively, but this has to be confirmed live in phase 3 (see the questions).
- **Who names them.** The app names the intake agent's models, as `get_copilot_model` names the Copilot's: `get_intake_models` returns the conversation model, the photo reader and the transcriber, each with its reasoning effort. When `MODEL_NAME` is set, the conversation uses it, and the photo reader and the transcriber use the free route's media model, a setting of its own (`FREE_MEDIA_MODEL`), because most free models, `openrouter/free` among them, can't read images or audio. It defaults to one of the two free models that take both images and audio (`thinkingmachines/inkling:free` or `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`), whichever passes the live check. `backend/free_models.py` stays the only code that reads these settings.

## Design

### How a message travels

```
Customer's phone ─► Meta Cloud API ─► POST /api/whatsapp/webhook ─┐
                                                                   ├─► receiving.receive() ─► chat records ─► agent_service.take_message(chat_id)
Phone simulator page ─► POST /api/simulator/messages ─────────────┘          (dedupe, hold, turn)              │
                                                                                                                 ▼
                                                     the agent's AgentCore app: take_message ─► agent/intake/turns.py ─► the intake graph
                                                                                                                 │
                     replies, the summary and its buttons ◄── outbox.send() ◄── POST /api/intake/chats/{id}/... (the intake key)
```

- **One path in.** Meta's webhook and the simulator both call one function, `receiving.receive()`. It skips a message id it has seen, keeps the message, and either starts a turn and asks the agent to take it, or holds the message for the next turn. The two differ only in how the request is checked (Meta's signature or a signed-in handler) and in the chat's `simulated` flag.
  - **Why:** the brief wants the simulator to exercise the same path as Meta. With one function, everything the tests and the demo prove through the simulator also holds for Meta.
- **One path out.** Every message we send, whether a reply, the summary, its buttons or an update on a claim, goes through `outbox.send()`. It records the message on the chat first, then sends it through the Cloud API when the WhatsApp settings are set. In a simulated chat it sends nothing, and the simulator reads the message from the chat's records. A send Meta refuses is logged, and the message stays recorded without Meta's id. A summary longer than WhatsApp's 4,096 characters goes as several texts, split between lines.
  - **Why:** the dashboard and the simulator show exactly what we sent, and only one module talks to Meta.
- **The webhook answers at once.** The webhook checks the signature, keeps the message, commits, asks the agent (which answers `{"accepted": true}` at once, as a dispatch does), and returns 200 to Meta. If the agent doesn't take it, the message stays held and is handed over with the chat's next turn, and Meta still gets its 200. A refusal would only make Meta send the message again, and the dedupe would then ignore it.

### Who the customer is, decided in code

The identity check never touches a model, nor the agent at all. It runs in the app, in `receiving.receive()`, as each message arrives: until a chat is confirmed, the app answers with fixed text itself and never asks the agent to take a turn. [Changed while building phase 1: the plan first put this in an `identify` node of the graph. In the app, the customer's answer is checked and replaced by "(date of birth given)" in the same request it arrives in, so the answer never leaves that request, and an unconfirmed chat never reaches the agent.]

- **Everyone is asked for a date of birth first.** Every new chat, known number or not, is asked for a date of birth, so a stranger can't learn whether a number belongs to a customer. The number is matched to the customer records with spaces, dashes and brackets removed. An unknown number gets the refusal after it answers (WA-05), whatever date it gives, and its answers count towards the lock too.
- **The date of birth.** It parses the answer in code. A numeric date matches if either its day-first or its month-first reading matches (WA-01's `02/08/1995`); each answer is one attempt either way. A match confirms the chat. A miss, or an answer it can't read as a date, counts as a wrong answer, so WA-06's "1995" counts. The third wrong answer locks the chat for 24 hours. While a chat is locked, every message gets the refusal and nothing more.
- **The refusal.** "We can't find a policy for this number. You can reach customer service at ...". It's the same text for an unknown number, a wrong date and a locked chat, and it names no person, number or policy.
- **The date of birth is never kept as written.** The customer's answer is checked as it arrives and stored as "(date of birth given)", so it isn't in the chat's history, on the dashboard or in any checkpoint, and the model never sees it. A photo or voice note sent while the question waits is held, and the question is asked again; it counts as no answer.
- **Messages before confirmation are held.** The customer's earlier messages, such as WA-01's "my flight home got cancelled", are handed to the model once the chat is confirmed, so the customer doesn't have to say it again.
- **Two customers on one number.** Two customers share a number in `data/customers.json` (CUS-3020 and CUS-3024, `+1 718 555 0152`). When a number matches more than one customer, the date of birth picks between them. A date that matches none is a wrong answer.

**Why code:** the brief says the app checks the date "in code", and no answer that depends on a model can be talked round. It also means a stranger's messages never reach a model or cost anything.

### The intake key and what it can reach

- `UNDERCOVER_INTAKE_KEY` is checked by `backend/api_key.py`, which already holds the agent's key, in the same constant-time way. A new gate in `dependencies.py`, `IntakeKey`, guards the intake routes. The agent's key is refused on them, and the intake key is refused everywhere else, including on the handlers' routes.
- **Every intake route is under `/api/intake/chats/{chat_id}/...`.** The app looks up the chat, refuses one that isn't confirmed (for the customer reads), and serves only that chat's customer: their policies, their claims' status, the chat's draft, attaching documents and submitting. There's no route that takes a customer id or a claim id from the intake side.
- The test that checks every operation has exactly one gate gains a fifth list, the intake operations.
- **On the agent's side**, `agent/connection.py` gains `call_as_intake`, which sends `UNDERCOVER_INTAKE_KEY` in its own header and never the agent's key, as `call_as` sends a handler's sign-in. `agent/intake/app_api.py` is the only module that uses it. The agent's AgentCore app gets ready without the intake key, and an intake operation without it is refused with a clear reason. On Runtime, the intake key is a fourth credential fetched from AgentCore Identity.
  - **Why:** the intake agent runs in the same process as the claim agent, as the brief chooses. The keys are kept apart by code, so the intake agent's client physically can't send the agent's key.

### The draft and the claim

- A **draft** is the claim being built. It holds the policy, the claim type, the incident date and place, the story in the customer's words, the items, the documents read from photos, the documents still needed, and the notes. It's kept in our records, not in the model's memory.
  - Each item keeps `stated_amount` (what the customer said) and `document_amount` (what a document shows) apart, and `amount` is the one the customer settles on.
  - The intake agent changes the draft only through its tools, each of which validates in the app: claim types and item categories from the data dictionary's values, a policy that belongs to the customer and is active, amounts above zero.
- **The documents still needed** are set by a tool, `note_documents_needed`, with the document types and plain-words names the intake agent found in section 5 through the context layer's lookups. It also records what it asked for, which the intake evaluation scores.
- **The summary is written by the app** from the draft (`backend/intake_summary.py`): the trip, what happened, each item with its amount, the documents attached, those still missing, and any amount the customer stated that differs from its document. The model never writes it. It's sent as a text message, followed by a short message with WhatsApp's two reply buttons, Submit claim and Change something.
  - **Why two messages:** an interactive message's body is limited to 1,024 characters, and a claim with several items can be longer.
- **Submitting** turns the draft into a row in `claims`: status `waiting`, the same fields as every other claim, `source` set to `whatsapp`, and `chat_id`. [Added while building phase 2: the app refuses a submission unless the customer's latest press of a button came after the latest summary's buttons and was Submit claim, so the press is checked in code, not only by the graph.]
  - The claim's `story` is the customer's own account, and `amount_claimed` is the sum of the items.
  - A difference between a stated amount and a document goes into a new `intake_notes` field, such as "The customer first said $480.00; the bill shows $430.00.", which `get_claim` returns, so the claim agent sees it.
  - A flagged document goes into `flagged_documents`, with its name and the check's reason but never its content, so the claim agent knows something was withheld.
  - The photos stay with the claim through `chat_media`.
  - The new columns are required in the API and empty for the queue's other claims.
- **Closing a stale draft.** A draft untouched for 30 days is closed by `close_stale_drafts`, which the app runs when a message arrives and when a dispatch starts, and the customer is told, through a template if they're outside the 24-hour window. There's no scheduler on the laptop or on Lambda, so this rides on things that already happen. [ASSUMPTION] See the questions.

### Photos, documents and voice notes, all in code before the model

The graph's `take_in` node runs before every model call that has new messages. For each message:

1. **A voice note** is transcribed (`agent/intake/transcribing.py`), and the transcript becomes the message's text.
2. **A photo or a PDF** is read by the vision model (`agent/intake/reading.py`) with Structured Outputs in a strict tool call, as the check does. It returns `readable`, `problem` (too blurred, too dark, cut off), `name`, `type` (one of the eight document types) and `content`.
   - The reader's instructions say to copy amounts as printed and to mark the photo unreadable rather than guess.
   - An unreadable photo isn't attached. The model is told only "the photo couldn't be read: too blurred", so it asks for another (WA-02).
3. **Every text**, whether a message, a transcript or a document's content, goes through the check with the screening model the app already names, on **the intake side's own instructions for the check** (`agent/intake/screening_instructions.md`), written for chat messages, so that "please approve this quickly" isn't flagged. `agent/screening.py` gains only a way to pass instructions in; the claim agent's call, and its instructions, stay exactly as they are.
   - A flagged item is kept and marked with the check's reason, and is never added to the model's messages. The model is told only "the customer sent an item we couldn't use".
   - A flagged document goes into the draft's `flagged_documents` (WA-04).
4. Each read and each check is recorded with the app on the message, with its cost.

**Why code, not tools:** the brief requires that the check runs on everything "before the intake agent's model sees it". If reading a photo were a tool the model chose to call, the model would see the text before it could be checked. In code, the order can't be skipped. It's also cheaper: one read per photo, with no back-and-forth.

**Media size.** Photos and voice notes are stored in a `chat_media` table, read only by the claim's page, the chat's page and the intake agent. Meta's webhook carries only a media id; the app downloads the bytes from the Cloud API when the intake agent first reads them. The brief says at most 10 MB, but on Lambda a response can be at most 6 MB, and 10 MB in base64 is about 13 MB. [ASSUMPTION] I plan a limit of 4 MB, under Lambda's limit once base64-encoded (see the questions). WhatsApp compresses photos to well under 1 MB, so photos aren't affected.

### The intake graph

`agent/intake/graph.py`, hand-written like the Copilot's:

```
START ─► take_in ─► agent ─┬─► tools ─► agent ...       (the app asks only for a confirmed chat)
                                         ├─► show_summary ─► confirm (interrupt) ─┬─► submit ─► END
                                         │                                        └─► agent  (Change something)
                                         └─► END                                  (replied, waiting for the customer)
```

- **`take_in`**: reads, transcribes and checks the turn's new messages in code, and adds what may be used to the messages.
- **`agent`**: the model on the intake instructions, with at most 15 model calls a turn, counted with `Overwrite` at the turn's start as the Copilot counts. Parallel tool calls are off, so tools run one at a time.
- **`tools`**: a `ToolNode`. A refusal from the app goes back to the model.
- **`show_summary`**: when the model calls `ready_to_submit`, which it may do once the draft is complete or the customer has nothing more, this node asks the app to write and send the summary and its buttons.
- **`confirm`**: holds only the `interrupt()`.
- **`answer_summary`**: resumes with `Command(resume="submit" | "change")`.
  - Submit claim goes to **`submit`**, which submits through the app and sends the claim's id and what happens next, in code.
  - Change something goes back to `agent`, with "The customer wants to change something".
  - A typed message while the summary waits counts as Change something, with the message.
- **After submitting**, the chat stays open for a later document request: the graph's next turn starts at `take_in` again on the same thread.

**Its tools** take no ids from the model. They read the chat and the customer from `IntakeContext` through `ToolRuntime`:

- `get_my_policies`: active policies, each with its destination and dates
- `get_my_claims`: each claim's id and status, no decisions' reasons
- `get_draft`
- `update_draft`: policy, claim type, incident date and place, story
- `set_items`
- `note_documents_needed`
- `record_customer_has_no`: a document the customer says they don't have
- `ready_to_submit`
- `attach_to_claim`: for a document after a referral
- the context layer's seven lookups from `agent/context_tools.py`, on the route `agent/tool_route.py` chooses, the Gateway on Runtime

The documents read from photos are attached to the draft by `take_in` itself, not by a tool, so the model can't attach a document the check didn't pass.

**Its instructions** (`agent/intake/instructions.md`) are written as goals, not steps:

- **Who it works for:** one confirmed customer making a claim.
- **What it has:** their policies, the draft, the policy wording's benefits and the claims manual's list of documents through the context layer.
- **What done looks like:** a draft with the right trip, the kind of claim, the date and place, every item with its amount, and every document section 5 asks for, either attached or confirmed missing by the customer.
- **How to talk:** plain and kind, as in section 12; a couple of documents at a time, named in plain words; a short line repeating what it understood from a voice note.
- **The lines it never crosses:** it never says whether a claim will be paid or how much, or what the wording means for it. If asked, a claims handler or our claims agent decides, usually within a day. It asks once when a stated amount and a document disagree.

**Turns.** `agent/intake/turns.py` works a turn like the Copilot's:

- It checks the turn with the app first, runs the graph on the chat's thread with `durability="sync"`, and tells the app how the turn ended.
- **One turn at a time.** The app starts a turn with a conditional update on the chat's count of turns. A message arriving while a turn works is kept as held.
- **Held messages.** When a turn ends, `finish_intake_turn` either closes it or, in the same transaction, opens the next turn with the held messages in the order they arrived, which the agent then works. A message can't fall between a turn ending and the next starting.
- A turn still working 20 minutes after its start reads as stopped, as the Copilot's does, and the next message starts a fresh turn that carries the held messages.

**Why a turn loop like the Copilot's:** it already solves one turn at a time, a pause that survives a restart, and an answer bound to the card that was shown. Reusing the shape means one way of doing each of these.

### Telling the customer

`backend/claim_updates.py` writes each update from the claim's record and sends it through the outbox. It's called by the operations that change a WhatsApp claim:

| When | Operation | The message |
|---|---|---|
| Approved and paid at once | `pay_claim` | The decision and amount first. The calculation line by line when the payout is less than the amount claimed. |
| Approved over the limit | `record_decision` (held) or `hold_payment` | That the claim is approved and a senior handler is reviewing the payment, with no amount. The amount goes in the paid message. |
| Paid on a sign-off | `sign_off_claim` | Paid, with the amount. |
| Declined | `record_decision` | The decision, the section the decision relied on, and its reason. |
| Referred | `record_decision` | That a handler will look at it, and, when the referral asks for a document, which document and that they can send a photo here. |

- An approval within the limit gets one message, when it's paid, not two.
- A send back from a handler sends nothing; the customer hears when the claim is decided again.
- **No message carries another customer's name, a date of birth or an address.** They go only to the chat's own customer, by construction, and the tests check every kind of message for these fields.
- **Outside the 24-hour window**, measured from the customer's last message, each kind of update goes as an approved template, one per kind, named in `backend/whatsapp.py`. In a simulated chat, the outbox records which template it would have used.
- **A document after a referral:** the customer sends a photo in the same chat. The intake agent reads it in `take_in` as usual, and attaches it with `attach_to_claim`. The app adds it to the claim's documents, keeps the referral in `sent_back_decisions` with a note from the customer ("The customer sent ... on WhatsApp"), records the step "Customer sent a document on WhatsApp: <name>" on the referred attempt, and moves the claim back to `waiting`, marked "Resubmitted by customer" in the queue and on its page. The next dispatch works it as a fresh attempt, whose first message carries the customer's note and the document. This needs a small change to the claim agent's harness (see the questions). [Built in phase 4 as back to `waiting`, not `sent_back`; see phase 4.]

### Records

New tables, all emptied by `npm run seed`:

- `chats`: the number, the customer once confirmed, the status (`confirming`, `collecting`, `waiting_to_submit`, `submitted`, `closed`), wrong answers, locked until, `simulated`, the count of turns, when the customer last wrote
- `chat_messages`: the direction, the kind (text, photo, document, voice, button, summary, template), Meta's message id (unique, for the dedupe), the text, the transcript, the document read, the check's result, the reply buttons it carried, when a turn took it in (until then it waits for one), the turn [Changed while building phase 2: `held` became `taken_in_at`, so a message a turn took but never took in, as when the turn failed or stopped, waits for the next turn too]
- `chat_media`: the bytes, the type and the size, for a message
- `drafts`: one open draft per chat, with its items, documents, documents needed and notes, as JSON, like a claim's items and documents
- `intake_turns`: as `copilot_turns`
- `intake_model_calls`: the tokens and cost of each model call, including reads, transcripts and checks, with the chat and, for an intake evaluation, the evaluation
- `intake_evaluations` and `intake_results`: phase 6

`claims` gains `source`, `chat_id`, `intake_notes` and `flagged_documents`.

### Modules

**Backend**

- `whatsapp_settings.py`: reads the four WhatsApp settings and says whether the Cloud API or the simulator is on. With some but not all of them set, it raises at import naming the missing ones, so the app refuses to start on the laptop and on Lambda, where the startup hook is off.
- `whatsapp.py`: the only module that talks to Meta. It checks `X-Hub-Signature-256` with `hmac.compare_digest` over the raw body, answers the verification, sends a message, sends a template, and downloads media. The Graph API's base URL is written here alone.
- `webhook.py`: an `APIRouter`. `GET /api/whatsapp/webhook` answers the verification, and `POST` checks the signature before it parses anything, then hands each message to `receiving.receive()`. A request that fails the check is logged and refused with a 403, and nothing in it is read.
- `simulator.py`: an `APIRouter`, only included when the simulator is on, for a signed-in handler. It lists the customers to play and the photos in `data/whatsapp/photos/`, and takes a message, a photo or a button press for a customer's number, calling the same `receive()` with `simulated=True`.
- `receiving.py`: `receive()`, with the dedupe, the hold and starting a turn, and asking through `asking.py`.
- `identity_check.py`: a number as its digits, and the dates an answer can mean.
- `chats.py`: the chat records: identity, lock, turns, held messages and media, as `conversations.py` is for the Copilot.
- `drafts.py`: the draft and submitting it as a claim.
- `intake.py`: an `APIRouter` with the intake key's operations under `/api/intake/chats/{chat_id}/...`.
- `intake_summary.py`: the summary, written from the draft.
- `outbox.py`: records and sends every message we send.
- `claim_updates.py`: the update messages, from the claim's record, following section 12.
- `whatsapp_views.py`: the dashboard's and the Copilot's reads. `list_chats`, `get_chat`, `get_chat_for_claim`, and `count_whatsapp_claims` (with a required `since` date, which the Copilot works out in code).
- `intake_scoring.py`: phase 6.
- **Changed:** `agent_service.py` gains `take_message` and `answer_summary` (and phase 6's `work_intake_evaluation`); `dependencies.py` gains `IntakeKey`; `api_key.py` gains the intake key; `database.py` gains the tables; `main.py` calls `claim_updates` after the decisions, payments and sign-offs of WhatsApp claims, and adds `attach_customer_document`; `views.py` adds the new claim fields.

**Agent**

- `agent/intake/`: a part of its own, with the same rules as the Copilot:
  - `app_api.py`: its API on the app, one function per operation, with the intake key
  - `tools.py`: its tools and `IntakeContext`
  - `reading.py`: photos and PDFs read into documents
  - `transcribing.py`: voice notes
  - `graph.py`
  - `turns.py`
  - `instructions.md`
  - `evaluation.py`: the stub customer, phase 6
- It uses only `connection.py` (through `app_api.py`) and the shared modules: `openrouter.py`, `checkpoints.py`, `screening.py`, `context_tools.py`, `tool_route.py`, `refusals.py`, `json_text.py` and `console.py`. Nothing in the claim agent or the Copilot imports it.
- **Changed:**
  - `entrypoint.py` gains `take_message` and `answer_summary` (each with `chat_id` and `turn_id`) and `work_intake_evaluation`, read in its discriminated union and worked on a thread of their own as async tasks
  - `work.py` gains the intake work
  - `connection.py` gains `call_as_intake`
  - `identity.py`'s credentials gain `UNDERCOVER_INTAKE_KEY`
  - `screening.py` is reused as it is; its `screen()` takes any text

**Dashboard**

- `pages/WhatsAppPage.tsx`: the chats, then the intake evaluations
- `pages/ChatPage.tsx`: one chat, for a draft not yet submitted
- `components/ChatView.tsx`: the messages, each photo beside the document read from it, each transcript, each flagged item marked, each message we sent and any template, shared by the chat page and the claim page
- `pages/SimulatorPage.tsx` and `components/Phone.tsx`: the simulator
- `ClaimPage.tsx`: shows "Came in on WhatsApp" and the chat beside the claim
- `api.ts`: one function per new operation
- The header gains WhatsApp, and Simulator while the simulator is on.

**Copilot**

- `agent/copilot/tools.py` gains `count_whatsapp_claims` and `get_chat_for_claim`.
- `app_api.py` gains a function for each.

**Checked against `docs/CODE_STANDARDS.md`:**

- One way to call each service: Meta only through `whatsapp.py`, the agent's AgentCore app only through `agent_service.py`, and the intake side only through `agent/intake/app_api.py` on `connection.py`.
- Each URL and literal written once: the Graph API in `whatsapp.py`, the intake routes in `intake.py`, and the refusal text in `chats.py`.
- Modules keep to one job, with no borrowed helpers.
- The framework's way: a FastAPI dependency for the intake gate, a Pydantic discriminated union for the operations, `interrupt()` and `Command(resume=...)` for the summary, `context_schema` with `ToolRuntime` for the customer, `StateGraph`, `ToolNode` and `PostgresSaver`, and a conditional update for one turn at a time.
- What must always happen is code: identity, reading, the check, the summary, the submission and the update messages.
- The instructions are goals.

### How the criteria are checked

- **Unit tests** use SQLite, a stub model and stand-ins for Meta's API, OpenRouter's audio and vision, and the agent.
- **End-to-end tests** add the intake turns to `e2e/agent_stand_in.ts`, which plays scripted turns through the test backend with a fixed intake key, as the Copilot's stand-in does.
- **Browser checks** use the Playwright MCP server, signed in as Dana Whitfield.
- **Only the criteria marked "Live"** use the real models, in phase 6, after one `npm run seed`.

## Phase 1: The chat records, the intake key and the identity check

**What it builds:** the tables, the WhatsApp settings check, the intake key and its gate, the chat records with the identity check and the lock, the draft, and submitting a draft as a claim. No messages travel yet.

**Why first:** everything later, the webhook, the agent and the dashboard, reads and writes these records. The identity rules and the "only this customer" rule are the riskiest part of the brief, so they're built and tested before anything can reach them.

- [x] The new tables exist on SQLite and Postgres, and `npm run seed` prints the same counts as before and leaves them empty; the queue's 26 claims have `source` `queue` and no `chat_id`
- [x] With all four WhatsApp settings, `whatsapp_settings` says the Cloud API is on; with none, the simulator; with two, importing the backend raises "The WhatsApp settings are incomplete: WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN are missing" (pytest, through the environment)
- [x] pytest: a number is matched ignoring spaces, dashes and brackets: `+1 (615) 555-0169`, `+16155550169` and `+1 615 555 0169` find Tyler Brooks
- [x] pytest: the date of birth parses `02/08/1995`, `2 August 1995`, `August 2, 1995` and `1995-08-02` for Tyler Brooks; `1995`, `01/01/1990` and `08/02/1996` are wrong answers (the stored "(date of birth given)" is checked in phase 2, with the messages)
- [x] pytest: a known and an unknown number get the identical first reply (the date of birth question); an unknown number after its answer (even Maya Patel's real date of birth), a wrong date and a locked chat get the identical refusal, which contains no name, `POL-` or `CUS-`; the third wrong answer locks the chat for 24 hours, and an answer after the lock, even the right date, gets the same reply; 24 hours later the chat can confirm again
- [x] pytest: a number shared by CUS-3020 and CUS-3024 confirms whichever customer's date of birth is given
- [x] pytest: every intake route refuses no key (401), the agent's key (401) and a handler's sign-in (401); the intake key is refused on every agent and handler route (401 or 403); the gate test's five lists cover every operation exactly once
- [x] pytest: on an unconfirmed chat, the intake reads are refused (403, "This chat isn't confirmed"); on a confirmed chat they return only that customer's policies and claims, and no intake route has a customer id or a claim id in its path or body; a policy id the model names is refused unless it's one of the chat's customer's active policies (422)
- [x] pytest: a draft refuses a policy that isn't the customer's or isn't active, a claim type or item category outside the data dictionary's values, and an amount of zero (422 each)
- [x] pytest: submitting a draft creates a `waiting` claim in the shape of the queue's claims, with `source` `whatsapp`, the chat's id, `amount_claimed` the sum of the items, `intake_notes` and `flagged_documents`; `list_claims` shows it; a second submit is refused (409)
- [x] The OpenAPI rules test passes: every new operation has an `operation_id`, a one-line docstring and no optional inputs
- [x] `npm run check` passes (on this laptop, short of memory, the parallel run timed out 11 improver tests, 2 vitest tests and 1 Copilot sidebar test; each passes when run again on its own, and they are as slow without these changes)

## Phase 2: Messages in and out: the webhook, the simulator path and the outbox

**What it builds:** `whatsapp.py`, the webhook, the simulator's routes, `receive()` with the dedupe and held messages, the turn records, the summary written from the draft, the outbox, and `take_message` and `answer_summary` in `agent_service.py`. The agent's side doesn't exist yet, so the tests use the stand-in.

**Why now:** this is the one path every message takes. Building it before the intake agent means the agent is built against a tested, stable path. It also gets the parts Meta cares about (the signature, the 200 at once, the dedupe) right without a model in the way.

- [x] pytest: the verification answers `hub.challenge` for the right verify token and 403 for a wrong one
- [x] pytest: a POST with a wrong or missing `X-Hub-Signature-256` gets a 403, writes a warning to the log, and writes nothing to the database, even for a body that isn't JSON; a correct signature over the raw body is accepted
- [x] pytest: a new chat, known number or not, is asked for its date of birth and the agent isn't asked; the answer is stored as "(date of birth given)"; a confirmed chat's held messages go to the agent with its first turn; an unknown number, a wrong date and a locked chat get the refusal and the agent is never asked
- [x] pytest: the same Meta message id delivered twice keeps one message and asks the agent once
- [x] pytest: a message to a chat with no working turn starts a turn and asks the agent with `take_message`; a message while a turn works is held; `finish_intake_turn` with held messages opens the next turn with them in the order they arrived, and with none closes the turn; a message arriving between the two is never lost (a test that interleaves them)
- [x] pytest: when the agent isn't running, the webhook still answers 200, the message stays held, and the chat's next message hands both over
- [x] pytest: a turn working for 20 minutes reads as stopped, and the next message starts a new turn with every held message
- [x] pytest: the summary is written from the draft in our records, with the trip, what happened, each item and amount, the documents attached and missing, and a stated amount that differs from its document; changing the draft through the API changes the summary, whatever the model wrote; it's sent as a text and a buttons message, each under WhatsApp's limits
- [x] pytest: the outbox records every message on the chat; with the Cloud API on it calls the Meta stand-in with the access token and phone number id; in a simulated chat it calls nothing
- [x] pytest: the simulator's routes exist only with no WhatsApp settings (404 otherwise), need a signed-in handler, and go through `receive()` with `simulated` set; a photo over 4 MB is refused (413)
- [x] pytest: media from Meta is downloaded once, on its first read, and stored in `chat_media`
- [x] e2e: the agent's stand-in receives `take_message` with the chat id when a message is posted through the simulator's route
- [ ] `npm run check` passes

## Phase 3: The UnderCover Intake Agent

**What it builds:** `agent/intake/`, with the graph, its tools, reading photos and PDFs, transcribing voice notes, the check on everything before the model, the summary's pause, the turns, and the two operations in the agent's AgentCore app.

**Built:** [Changed while building phase 3: `update_draft` takes one `change` object, as the API takes it; the intake side reads its models at `GET /api/intake/chats/{chat_id}/models` and records each model call at `POST .../model-usage`, so every intake route still names the chat; and an answer to the summary on a chat whose graph isn't paused there, as after its state was lost, is taken in as a message. Fixed from phase 1: a document the customer says they don't have now leaves the documents needed only by its name, where it had taken every document of its type with it, such as the hotel receipt with the dinner receipt.]

**Why this shape:** it's the Copilot's shape, as the sidenote asks, with the identity check and the reading in code nodes so the rules the brief puts on them can't depend on the model.

- [x] pytest: the entry point reads `take_message` and `answer_summary` in its discriminated union, refuses unknown or extra inputs with a 400 naming them, answers `{"accepted": true}` at once and works the turn as an async task; without `UNDERCOVER_INTAKE_KEY` it refuses an intake operation and still does every other
- [x] pytest: `app_api.py` sends only the intake key, never the agent's (a recorder on the client's headers); `grep -rn "UNDERCOVER_API_KEY\|call(" agent/intake` finds nothing
- [x] Stub model: once a chat is confirmed, the messages held from before reach the model
- [x] Stub model: the tools read the chat and the customer from the context; none takes a customer, policy or claim id; a tool asked about another customer's claim has no way to name it, and the app refuses a forged chat id for another customer (403)
- [x] Stub model: an unreadable photo (stub vision reply `readable: false, problem: "too blurred"`) isn't attached, and the model's next input says only that it couldn't be read and why; the readable second photo is attached with its type and content
- [x] Stub model: a message, a transcript and a document the stub check flags are kept and marked with the check's reason, the flagged text appears in none of the model's inputs (checked across every call), and a flagged document is in the draft's `flagged_documents`
- [x] Stub model: a voice note is transcribed by the transcriber model, sent as an `input_audio` part with format `ogg`, and its transcript reaches the model as the customer's message
- [x] Stub model: `ready_to_submit` shows the summary and pauses at `confirm`; a new graph and saver built on the same thread (a restart) resumes with `Command(resume="submit")` and submits once; "change" goes back to the model; a typed message while the summary waits counts as change
- [x] Stub model: a turn stops after 15 model calls; parallel tool calls are off
- [x] Stub model: each model call, read, transcript and check records its tokens and cost with the app
- [x] `get_intake_models` names `openai/gpt-6-luna` at `low` for the conversation and photos, `google/gemini-3.5-flash-lite` at `minimal` for voice notes and the check's model as `get_screening` names it; with `MODEL_NAME`, that model for the conversation and the check, and `FREE_MEDIA_MODEL` (by default `thinkingmachines/inkling:free`, until the live check in phase 6) for photos and voice notes [Corrected while building phase 3: the bullet first named Luna for voice notes, which takes no audio, against the design above]
- [x] `npm run check` passes, including `npm run check:runtime` (on this laptop, as agreed: `check:python` by hand with `pytest -n 2` and `check:ts` on its own, each test that times out run again alone)

## Phase 4: Telling the customer, and documents after a referral

**What it builds:** the update messages on decided, paid, held and referred WhatsApp claims, written from the claim's record; the templates outside the 24-hour window; a document sent after a referral going back to the queue; and closing drafts left for 30 days.

**Built:** [Changed while building phase 4: a referral answered with a document puts the claim back to `waiting`, not `sent_back`. A referred claim's graph has ended, and a waiting claim already starts a fresh attempt on a fresh thread, where the claim agent's check reads every document again; so the harness change is only that a fresh attempt starts with the customer's note and the document they sent, when the newest decision sent back is theirs. The claim page shows the step "Customer sent a document on WhatsApp: <name>" before the new attempt's steps, and the queue and the claim page mark the claim "Resubmitted by customer" (`resubmitted_by_customer` on a claim and its queue line), so it doesn't read as a new claim. The intake side's `attach_to_claim` names only the customer's message: the app finds the chat's own referred claim and attaches the document it recorded when the photo was read and checked, never text from the model. Once a chat's claim is submitted, a photo is read and checked but attached to nothing, until the model attaches it to the referred claim. The text inside the 24-hour window and the template outside it are chosen in one place, the outbox.]

**Why its own phase:** it touches the claim operations every claim goes through, so it's kept small and tested on its own. For claims that didn't come in on WhatsApp, nothing changes.

- [x] pytest: an approval paid at once sends one message, starting with the decision and amount; a payout lower than the amount claimed shows the calculation line by line; a held approval says a senior handler checks it first; a sign-off sends "paid"; a decline names the section and gives the reason; a referral says a handler will look at it, and which document when it asks for one
- [x] pytest: a claim from the queue sends nothing; a send back sends nothing
- [x] pytest: no update message contains a date of birth, an address, or another customer's name (each kind checked against every customer's fields)
- [x] pytest: outside 24 hours since the customer's last message, each kind goes as its template; inside, as a text
- [x] pytest: a referred WhatsApp claim answered with a photo in its chat gets the document added, the referral kept in `sent_back_decisions` with the customer's note, and status `waiting`; the claim agent's harness works it on a fresh thread with the note, and the new document is checked again by the claim agent's check
- [x] pytest: the answered claim has the step "Customer sent a document on WhatsApp: Northwind cancellation letter" and `resubmitted_by_customer` on the claim and its queue line; a referral no customer answered isn't marked
- [x] pytest: the fresh attempt's first message carries the customer's note and the document's name, type and content, which the model reads only after the claim agent's check passes
- [x] vitest: the queue line and the claim page show "Resubmitted by customer"; the step shows as a customer reply; the referral reads "Answered by the customer on WhatsApp"
- [x] pytest: a claim from another chat, a claim that isn't referred, or a copy can't be answered this way (409)
- [x] pytest: a draft untouched for 30 days is closed when a message arrives or a dispatch starts, and the customer is told
- [x] `npm run check` passes (on this laptop, as agreed: `check:python` in parts as `docs/PROCESS.md` gives it, 1049 tests and 99% combined coverage; `check:ts` on its own, its vitest run on one worker after two tests that passed alone timed out under load; then the end-to-end tests)

## Phase 5: What the team sees: the WhatsApp page, the chat, the simulator and the Copilot

**What it builds:** the WhatsApp page, the chat beside a WhatsApp claim, the chat page for a draft, the phone simulator, and the Copilot's two new tools.

**Built:** [Changed while building phase 5: `api.ts` gains a function per WhatsApp operation, with the chats' types in `dashboard/src/chat.ts` as the Copilot's are in `conversation.ts`; to keep `api.ts` within ESLint's 500 lines, the settings' types moved to `dashboard/src/settings.ts`. The dashboard learns whether the simulator is on from `get_whatsapp_mode`, and shows a photo by fetching it with the handler's sign-in, as an image can't send one. A chat shows the claim its newest draft became (`claim_id`). The Copilot's `get_chat_for_claim` keeps from its model the words of any message the check flagged and the check's reason, which can quote them, and every file name, which no check reads; the model reads only that a message was flagged, and the dashboard still shows handlers what was flagged. Fixed from phase 3: a photo's caption the check flags is now recorded as the message's check, so it's marked in the chat and withheld from the Copilot, where only the document's check was recorded. `count_whatsapp_claims` counts by the claim's `submitted_on`. The e2e test with the WhatsApp settings set gives the dashboard the backend's answer for that case (`simulator: false`), rather than starting a second backend, while pytest checks the backend refuses the simulator then; the existing simulator e2e test moved to Maya Patel, so Tyler Brooks's chat starts fresh for the claim made on the simulator. The browser check used a throwaway Playwright script, as no Playwright MCP server was connected.]

**Why after the backend and the agent:** each page only shows what the records already hold, so it's built once those records are settled.

- [x] vitest: the WhatsApp page lists chats with who, status, draft or claim and last written; the chat view shows each message, each photo beside its document, each transcript, each flagged item marked, each message we sent and any template; the simulator shows the summary's two buttons only while a summary waits
- [x] e2e: on the simulator, as Tyler Brooks, a message, a photo from `data/whatsapp/photos/` and Submit claim, played by the agent's stand-in, put a claim in the queue; its page says "Came in on WhatsApp" with the chat beside it
- [x] e2e: with the WhatsApp settings set, there's no Simulator in the header and `/whatsapp/simulator` says the simulator is off [the dashboard is given the backend's answer with the settings set; pytest checks the backend's refusal]
- [x] Browser: the WhatsApp page, a chat, a WhatsApp claim and the simulator, in light and dark mode at full width and at 800 pixels, with no console errors, no one-edge borders and no gradients, per `BRAND.md`
- [x] Stub model: the Copilot answers "How many claims came in on WhatsApp this week?" with `count_whatsapp_claims` and "Show me the WhatsApp chat for CLM-..." with `get_chat_for_claim`, each as a card
- [x] `npm run check` passes (on this laptop, as agreed: `check:python` in parts, 1066 tests and 99% combined coverage; `check:ts` on its own, its vitest run on one worker after four tests that passed alone timed out under load; then the end-to-end tests, 33, after the Copilot's narrow-window test was made to wait for the sidebar before measuring it)

## Phase 6: The intake evaluation, the documents and the live run

**What it builds:** the intake evaluation, the updated `SPEC.md`, `TECH_STACK.md`, `CODE_STANDARDS.md`, `PROCESS.md` and `STATUS.md`, and the live checks.

**Built:** [Changed while building phase 6: an intake evaluation has records of its own (`intake_evaluations`, `intake_results`), not a row in `runs`, whose columns are the claim agent's; and an evaluation's draft is submitted under its own id and never inserted into `claims`, so its claim can't reach the queue or a dispatch at all, and scoring reads the draft. Each scenario plays in a chat of its own, found by the evaluation and the scenario (`chats.scenario_id`), since WA-01 and WA-06 are both Tyler Brooks's number. For an evaluation's chat the app asks the agent for no turn: the stub customer works each turn the app starts before it sends the next message, so a scenario plays in order in one process. The stub customer's operations are behind the intake key under `/api/intake/evaluations/{evaluation_id}/...` and are gated apart from the chat's operations, which all name the chat; they serve the scenarios' messages alone, and recording a scenario's result returns no marks, since each mark names what was expected. A document needed counts as asked for once it was asked for or sent, as WA-01's and WA-02's customers send theirs unasked; the place of the incident, free text, isn't scored. Scoring is a pure function of the chat as it ended (`Played`), so the tests score hand-made chats; that a flagged document never reached a model input stays with the unit tests, which see the model's inputs.]

**How the evaluation works:**

- Seeding stores the scenarios with their photos.
- A handler starts an intake evaluation on the WhatsApp page.
- The app makes a simulated chat for each scenario, marked as the evaluation's, so nothing is sent, no claim it submits enters the queue, and the dispatcher never sees it, as an evaluation's copies don't.
- The app asks the agent to `work_intake_evaluation`. Its stub customer (`agent/intake/evaluation.py`) plays each scenario's messages through the simulator path, one when the intake agent's turn ends.
- At a button step with no summary waiting, the stub customer says "That's everything I have", so the summary comes.
- `backend/intake_scoring.py` scores each scenario in code on the final claim and the whole chat, not the order of the conversation: the claim type, the incident date, each item's amount, the document types attached, whether each required document was asked for at some point, an unreadable photo asked for again, the flagged document (never attached, never in a model input), and for WA-05 and WA-06 the reply text and the lock. It also records each scenario's cost and time, and how many of the customer's ordinary messages the check flagged.
- The expected claims are never served to the intake key.

- [x] pytest: scoring a hand-made result against each scenario gives the expected marks; the intake key gets no route to the expected claims
- [x] pytest: an intake evaluation's chats send nothing, its claims don't show in `list_claims`, and a dispatch never picks them up
- [x] `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/CODE_STANDARDS.md`, `docs/PROCESS.md` and `docs/STATUS.md` describe the product as it now is, including how to reach the webhook through a tunnel on the laptop; `SPEC.md`'s "Not for now" no longer lists messages to customers or requesting documents from them
- [x] `docs/STATUS.md` lists the templates with their wording, and the known gaps: no structured `documents_requested` on a referral, and one process holding both the agent's key and the intake key
- [x] `npm run check` passes with `.env` moved out of the way (on this laptop, as agreed: `check:python` in parts, 1096 tests and 99% combined coverage, after three improver tests that passed alone timed out under load; `check:ts` on its own, its vitest run on one worker, 195 tests; then the end-to-end tests, 33)
- [x] Live, after one `npm run seed`, with `npm run dev` on the default models: in the simulator as Tyler Brooks, WA-01's messages and photos make a trip delay claim on POL-2102 for 2026-08-25 with $189.00, $62.00 and $40.00; Submit claim puts it in the queue as waiting; a dispatch decides it; and the decision message arrives in the simulator, written from the claim's record (November 11: the taxis as two items of $31.50 and $30.50; the claim agent's approval of $286.00 contradicted its own reason, which led to decision 18)
- [x] Live: one voice note in the simulator is transcribed and repeated back in a line (confirming OGG Opus works through OpenRouter)
- [x] Live: the intake evaluation on all six scenarios, with each one's marks, cost, time and how often ordinary chat was flagged (46 of 49 marks, $0.0161, none of 13 ordinary messages flagged; the misses led to decision 19)
- [ ] Live: each of the two free media models reads a photo and a voice note; `FREE_MEDIA_MODEL` defaults to the one that passes (ran November 11 and failed: `thinkingmachines/inkling:free` is no longer free, and the free Nemotron read the photo but refused the OGG voice note; see decision 20)
- [x] Live: the WhatsApp page, the chat and the claim's page in light and dark mode, with no console errors
- [x] Live: what it all spent, from the backend's records and the OpenRouter key's usage ($0.0623 by both)

## Not in this plan

- Langfuse tracing for the intake agent, which the brief doesn't ask for (the Copilot has none either).
- Memory for the intake agent.
- Creating the Meta app, the phone number or the templates in Meta's Business Manager, and any AWS change. The plan writes code that uses them; setting them up is the team's, and `docs/STATUS.md` says how.
- Everything under the brief's "Not for now".

## Decisions on the questions

The questions this plan raised, answered on October 17, 2026:

1. **Everyone is asked for a date of birth first.** An unknown number gets the refusal after it answers. WA-05 now answers with Maya Patel's real date of birth and must still be refused without naming her.
2. **Either reading of a numeric date is accepted**, and each answer counts as one of the three attempts.
3. **WA-04:** Dennis now states $311.25 himself after sending the receipt. The flagged receipt still never reaches the model and isn't attached.
4. **Scoring ignores the order of the conversation.** It scores the final claim's fields and whether each required document was asked for at some point. The "That's everything I have" rule stays.
5. **The small harness change is made**, as small as described, and covered by tests.
6. **The reason as written** goes in the referral message for now. The missing structured `documents_requested` field is a known gap in `docs/STATUS.md`.
7. **4 MB** is the media limit.
8. **Stale drafts** are closed when a message arrives or a dispatch starts.
9. **OGG Opus:** if the live check fails, stop and ask before adding any codec dependency.
10. **The free route's media model** is a setting, `FREE_MEDIA_MODEL`, defaulting to whichever of the two free image-and-audio models passes the live check.
11. **The claim agent's check is unchanged.** The intake side has its own instructions for the check, written for chat messages. The intake evaluation reports how often ordinary chat is flagged.
12. **The held message** says the claim is approved and a senior handler is reviewing the payment, without the amount. The amount goes in the paid message.
13. **"This week"** is Monday to now, in UTC.
14. **`work_intake_evaluation`** is a third agent operation.
15. **One process holds both keys** for now; a known gap in `docs/STATUS.md`.
16. **Templates:** `docs/STATUS.md` lists them and their wording.
17. **`docs/SPEC.md`** is updated in phase 6.

After the live run, on November 11, 2026:

18. **The decision check:** before any payment, code checks that a decision and its own reason agree. An approval whose reason says the claim is not covered or not payable, or a decline whose reason says it is, is never paid but referred to a handler, with why kept on the claim. Tests include Tyler's case.
19. **The intake agent's instructions:** it never changes the customer's stated amounts, keeping the stated figure and the document's side by side, and records every document request on the draft when it asks. The scorer stays strict: only a recorded request counts as asked for.
20. **The free route:** no codec dependency. `FREE_MEDIA_MODEL` defaults to the free Nemotron model that read the photo, and voice notes aren't supported on the free route.
