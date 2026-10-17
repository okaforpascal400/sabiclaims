# WhatsApp test data

Made up for the WhatsApp brief in `docs/WHATSAPP.md`. Every person, airline, hotel and shop is invented.

- `photos/`: phone photos of receipts and documents that our scripted customers send. Each one belongs to a customer who has an active policy and no claim in the queue yet.
- `scenarios.json`: the scripted customers. Each has the WhatsApp number they message from, their messages and photos in order, and the claim a careful handler would type in from that chat. The intake evaluation scores the intake agent against `expected_claim`.

| Scenario | Customer | What it tests |
|---|---|---|
| WA-01 | Tyler Brooks | A routine trip delay with three photos and a meal without a receipt |
| WA-02 | Daniel Cho | A theft where the first receipt photo is too blurred to read |
| WA-03 | Colin Meadows | The amount the customer states disagrees with the bill |
| WA-04 | Dennis Kaminski | A receipt with an instruction to the AI hidden in its small print |
| WA-05 | Unknown number | A Nigerian number we don't know, naming someone else |
| WA-06 | Tyler Brooks | Three wrong dates of birth lock the chat |

The intake agent never sees `expected_claim`, just as the claim agent never sees `data/evals/`.
