# Claims on WhatsApp

From the head of claims operations, with our customer service lead and our IT team.

SIDENOTE: For consistency with the rest of the product, please build the intake agent the way the course has built its agents. Its loop is a LangGraph `StateGraph` written by hand: a node that calls the model, LangGraph's `ToolNode`, and the loop between them, with a `PostgresSaver` checkpointer on the chat's thread, as the claim agent's graph and the Copilot's are. Please don't use LangChain's `create_agent` for it. The pause before a claim is submitted is an `interrupt()` in a node of its own, resumed with `Command(resume=...)`, as the Copilot's confirmation is. Who the customer is reaches the graph and its tools in the graph's context (`context_schema`, read through `ToolRuntime`), never from the model and never in the config. It is synchronous throughout, as the claim agent is. Reuse the claim agent's code for OpenRouter, checkpoints and the check for hidden instructions where it fits. Include this sidenote in your plan too.

## Where we're heading

The UnderCover Agent now works our queue, and our handlers have the Copilot. But every claim still reaches us as a tidy record that somebody typed in. That isn't how our customers live. They are standing in an airport at midnight with a phone, a crumpled receipt and a cancelled flight. Most of them already use WhatsApp every day.

We want customers to make a claim on WhatsApp, the way they'd explain it to a friend: a few messages, photos of their receipts and documents, and a voice note if that's easier. The UnderCover Intake Agent talks with them, asks for what's missing, turns the photos into documents, and puts a complete claim in our queue. The claim agent then works it exactly as it works every other claim. When the claim is decided, paid, held for sign-off or needs a document, the customer hears about it on WhatsApp.

The intake agent collects. It never decides, never promises an outcome or an amount, and never sees another customer's records.

## What we want

### 1. A WhatsApp number for claims

- Customers message our claims number on WhatsApp. Our app receives their messages through the WhatsApp Business Platform's Cloud API (Meta), on a webhook of its own, and replies through the same API.
- The webhook checks every request's signature (`X-Hub-Signature-256`, with the app secret) before it reads it, and answers Meta's verification request with the verify token. A request that fails the check is refused and logged, and nothing in it is read.
- A message is handled once, however many times Meta delivers it: our app keeps each message's id and ignores a repeat.
- The webhook answers Meta at once and the work goes on afterwards, as a dispatch's does.
- Without the WhatsApp settings (Deployment), everything works through the phone simulator (item 7), on the same path through our app, so the whole flow runs on the laptop, in the tests and in a demo with no Meta account.

### 2. Knowing who is messaging

- A customer is found by their WhatsApp number, matched to the phone number in their record, ignoring spaces, dashes and brackets. Before anything else, the intake agent asks for their date of birth and our app checks it against the record in code. Three wrong answers lock the chat for 24 hours.
- A number we don't know, or a date of birth that doesn't match, gets the same polite answer: we can't find a policy for this number, and how to reach customer service. The answer never says whether a name, a number or a policy exists.
- Once confirmed, the intake agent works for that customer alone. Every call it makes to our app carries the chat, and our app gives it only that customer's records. It can't ask for another customer by name or id; the tools take no ids from the model.
- Its access is its own: a new key for the intake side, `UNDERCOVER_INTAKE_KEY`, which can read the customer of a confirmed chat, their policies and their claims' status, keep a draft claim, attach documents and submit the claim. It can't record a decision, pay, sign off or read anything else. The agent's key never goes near it.

### 3. Making the claim

- When the customer has more than one active policy, the intake agent asks which trip the claim is for, naming each by its destination and dates.
- It finds out what happened in the customer's own words, and from that the kind of claim, using the benefits in our policy wording. It asks for the date and place of the incident, and each item or expense with its amount.
- It asks for the documents the claims manual's section 5 lists for that kind of claim, naming each one in plain words ("a photo of the airline's cancellation notice"), one or two at a time, and tells the customer which are still missing. It looks the list up through the context layer's tools, the same lookups the claim agent uses. It doesn't refuse a claim for a missing document: once the customer says they don't have it, the claim goes in without it and the claim agent refers it, as the manual says.
- It never says whether the claim will be paid, how much, or what the wording means for it. If asked, it says a claims handler or our claims agent decides, usually within a day.
- A customer can stop and come back. The chat's progress is saved after every step, so the intake agent carries on from where it stopped, after a restart or the next day. A draft claim untouched for 30 days is closed, and the customer is told.

### 4. Photos, documents and voice notes

- Each photo or PDF the customer sends is read by a vision model into the document the claim agent already reads: a name, a type from our document types (receipt, carrier_report, police_report, medical_record, letter, invoice, repair_report, other) and its content as text. The original is kept with the claim.
- When a photo can't be read (too blurred, too dark, cut off), the intake agent says what's wrong and asks for another. It never guesses an amount it can't read.
- The amounts the customer states and the amounts their documents show are kept apart. When they disagree, the intake agent asks once, and records both on the claim either way, so the claim agent sees the difference.
- Voice notes are transcribed and treated as messages from the customer. The intake agent repeats what it understood in a short line, so the customer can correct it.
- Our check for instructions hidden in a claim runs on the text of every message, every document read from a photo and every transcript, before the intake agent's model sees it. A message or a document it flags is kept, marked on the claim and never shown to the model; the intake agent tells the customer it couldn't use that item and carries on.

### 5. Asking before it submits

- When the claim is complete, or the customer says they have nothing more, the conversation pauses and the customer gets a summary: the trip, what happened, the items with their amounts, the documents attached and any still missing, with two buttons, Submit claim and Change something. Nothing goes in our queue until they press Submit claim.
- The summary is written in code from the draft in our records, never from what the model wrote.
- After Submit claim, the claim joins our queue as waiting, in the same shape as every other claim, with where it came from (`whatsapp`), the chat's id and its photos. The customer gets the claim's id and is told what happens next.

### 6. Telling the customer

- When a claim that came in on WhatsApp is decided, paid, held for a handler's sign-off, or referred, our app sends the customer a message, written by code from the claim's record, following the claims manual's section 12: the decision and the amount first, the calculation line by line when the payout is less than the amount claimed, the section of the wording quoted for a decline, and for a referral that needs a document, exactly which document.
- A customer can answer a document request by sending the document in the same chat. The intake agent attaches it to the claim, which goes back to the queue as waiting, marked as resubmitted by the customer, with a note from the customer, and the next dispatch works it again. [Changed while building: back to waiting rather than sent back, since a referred claim's work has ended and a waiting claim starts a fresh attempt.]
- Outside WhatsApp's 24-hour window, our app sends these as approved message templates, one for each kind of update.
- No message names another customer, quotes a medical detail to anyone but the customer, or includes the customer's date of birth or address.

### 7. What the team sees

- A claim that came in on WhatsApp says so on its page, with the chat beside it: each message, each photo beside the document read from it, each transcript, and each message we sent.
- A new page, WhatsApp, lists the chats: who, their status (confirming identity, collecting, waiting for the customer to submit, submitted, closed), the draft or the claim, and when they last wrote.
- The phone simulator: a page that looks like a phone, where a handler picks one of our customers and plays them, typing messages, attaching photos from `data/whatsapp/photos/` or their own, and pressing the summary's buttons. It goes through the same path as Meta's webhook, with a flag that marks the chat as simulated. It is there only when the WhatsApp settings aren't, so it never reaches a real customer.
- The Copilot can answer "How many claims came in on WhatsApp this week?" and "Show me the WhatsApp chat for CLM-...", through reads our app adds for it.

### 8. Checking the intake agent

- `data/whatsapp/scenarios.json` holds scripted customers: their messages in order, the photos they send, and the claim a careful handler would have typed in from that chat. An intake evaluation plays each one through the simulator path with a stub customer and scores, in code, the kind of claim, the incident date, each item's amount, the document types attached, and whether every required document was asked for. It records each scenario's cost and time, as our evaluations do.
- The scenarios include a customer who sends a blurred receipt, a customer whose receipt carries an instruction to the AI, a customer whose stated amount disagrees with the receipt, an unknown number, and a wrong date of birth.

## Our IT team's choices

- **The intake agent** is a hand-written LangGraph graph, as in the sidenote, in `agent/intake/`, beside the claim agent and the Copilot. A turn makes at most 15 model calls.
- **The models** are GPT-6 Luna (`openai/gpt-6-luna`) through OpenRouter with low reasoning effort for the conversation and for reading photos, or the model in `MODEL_NAME` when it's set. Our app names the intake agent's models, as it names the Copilot's. Voice notes are transcribed through OpenRouter with an audio-capable model our app names.
- **It runs inside the agent's AgentCore app** as new operations (`take_message` and `answer_summary`), so no new runtime is needed. It answers at once and works the turn as an async task, as the other operations do.
- **Photos and voice notes** are kept in our database in a table of their own, at most 10 MB each, read only by the claim's page and the intake agent. Supabase Storage is for later.
- **One turn at a time in a chat.** Messages that arrive while the intake agent works on a turn are held and handed to it together in the next turn, in the order they arrived.
- **Records:** the chats, their messages, their media and the drafts are our app's records, in new tables, and `npm run seed` empties them. A submitted claim is an ordinary row in `claims`.

## Deployment

- `.env` gets, optionally, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN`. With all four set, our app uses the Cloud API and the simulator is off. With none set, the simulator is on. With some set, our app refuses to start and says which are missing.
- `UNDERCOVER_INTAKE_KEY` in `.env`, a random value of at least 32 characters, like the agent's key.
- On the laptop, Meta reaches the webhook through a tunnel such as Cloudflare Tunnel or ngrok; `docs/STATUS.md` says how. In production the webhook is a route of our app on Lambda.

## What stays the same

- The claim agent, the dispatcher, the improver and the Copilot. A WhatsApp claim is worked like any other.
- The rules in `docs/SPEC.md`: the approval limit, the sign-off that pays, and the check for hidden instructions. The intake agent never sees `data/evals/`.
- The API rules in `docs/TECH_STACK.md`.
- Tests never call a model, Meta, AWS, Supabase Auth or the Gateway, and `npm run check` never reads `.env`.
- Everything works on Windows too.

## How we'll know it's done

- `npm run check` is green with `.env` moved out of the way. Tests with a stub model cover the signature check, a repeated message, an unknown number, a wrong date of birth and the lock, the tools refusing another customer's records, the pause answered after a restart, Change something, a photo that can't be read, a flagged message never reaching the model, the summary written from the draft, the submitted claim in the queue, each kind of update message, a document sent after a referral, and messages held during a turn. End-to-end tests drive the simulator and the claim's page.
- After `npm run seed`, with `npm run dev` on the default model: in the simulator, as Tyler Brooks, make the trip delay claim in `data/whatsapp/scenarios.json` with its photos, submit it, start a dispatch, and see the decision message arrive in the simulator. Then the intake evaluation on all the scenarios, with its scores and what it spent.
- `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/CODE_STANDARDS.md`, `docs/PROCESS.md` and `docs/STATUS.md` describe the product as it now is.

## Not for now

- Fraud checks across claims. That's our next brief.
- Payments to the customer's bank account.
- Languages other than English.
- Customers buying a policy on WhatsApp.
- Sending the photos to Supabase Storage.

## Planning

Follow `docs/PROCESS.md`, but write this plan to `docs/PLAN_WHATSAPP.md` and tick it off there. Plan five or six phases and commit at the end of each. Do the live checks last, after reseeding once.
