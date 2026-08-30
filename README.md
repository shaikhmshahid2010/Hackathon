project screenshot aur recoding 

https://drive.google.com/drive/folders/1FgrsxGlGIG3tXfBsDR5nO3ot0PaYqhQ8?usp=sharing



# ShopBot — Customer Support & Order Assistant (GenAI Hackathon Submission)

A Flask web app for an online store's chatbot that handles **both** FAQ
support (via RAG) **and** order placement/tracking/cancellation, inside the
same conversation — the bot decides which one a message needs, the user
never picks a mode.

---

## 1. What was built

### User side
- Register / log in
- Multiple, separate chats per user (ChatGPT-style sidebar), each with its
  own persisted history
- One chat handles both:
  - **FAQ questions** — answered strictly from an admin-uploaded knowledge
    base (RAG), with an honest "I don't have enough information" refusal
    when the knowledge base doesn't cover it
  - **Order actions** — place an order, track an order by order number,
    cancel an order — all inside the same conversation
- The bot figures out which of the above a message needs by itself (see
  Architecture below) — no manual mode switch

### Admin side
- Separate admin login (seeded via CLI, not the public signup form)
- Upload FAQ documents (PDF, TXT, or JSON) and trigger background ingestion
- Delete a document — this **removes its chunks from the vector store**
  (rebuilds the FAISS index from the surviving chunks), not just hides it in
  the UI
- Usage dashboard: total tokens and estimated cost, broken down **per user**
  and **per individual chat**, plus an intent breakdown (how many messages
  were FAQ vs. place/track/cancel)
- Drill into any user's list of chats, and into any single chat to see every
  message with its per-message token count, estimated cost, and latency

---

## 2. Architecture — how FAQ vs. order intent is decided

Rather than a separate "classify this message" step, the app uses **Gemini's
function-calling** feature as the intent router:

1. For every incoming message, the app first retrieves the top-K most
   relevant chunks from the FAISS vector store (cheap, always done) and
   includes them in the prompt as `CONTEXT`.
2. Three Python functions — `place_order`, `track_order`, `cancel_order` —
   are registered as **tools** the model can call, each with a docstring
   describing exactly when to use it (this docstring is what Gemini uses to
   decide whether/which tool applies).
3. The model reads the user's message plus the retrieved `CONTEXT` and
   **decides for itself**:
   - If the message is about placing/tracking/cancelling an order, it calls
     the matching tool. The Python SDK executes the tool automatically
     (`enable_automatic_function_calling=True`), the tool runs real database
     operations (creates/looks up/cancels an `Order` row scoped to the
     logged-in user), and the result is fed back to the model to produce a
     natural-language reply ("Your order ORD-AB12CD34 has been placed...").
   - If no tool is relevant, the model answers as an FAQ question, but the
     system prompt forces it to answer **only** from the `CONTEXT` block and
     to say a fixed refusal sentence if the context isn't enough — this is
     the same grounding discipline as a pure RAG app.
4. Whichever tool was called (or none, for FAQ) is recorded on the message
   as its `intent`, which powers the admin's intent-breakdown chart.

This means the routing logic doesn't live in a separate if/else block that
tries to guess intent from keywords — it's delegated to the LLM's own
judgment, which is far more robust to phrasing variety ("I'd like to buy a
mouse" / "can I get 2 wireless mice" / "place an order for..." all correctly
trigger `place_order`).

### Token / cost tracking
Every assistant reply's `usage_metadata` (prompt tokens + completion tokens)
from the Gemini response is stored per-message. The admin dashboard
aggregates these per user and per conversation, and estimates a dollar cost
using configurable `PRICE_PER_1K_INPUT_TOKENS` / `PRICE_PER_1K_OUTPUT_TOKENS`
env vars — **update these to your actual current provider pricing**; they
are not fetched automatically and the dashboard clearly labels the total as
an *estimate*.

### FAISS concurrency & multi-format ingestion
Same approach as a standard RAG pipeline: a single `threading.Lock` in
`app/rag/store.py` guards all FAISS reads/writes; ingestion runs in a
background `threading.Thread` so uploading a document doesn't block the
server; `.pdf`, `.txt`, and `.json` all go through format-specific
extractors that produce plain text, then share one chunker/embedder/FAISS
pipeline.

---

## 3. Stack

- **Backend**: Flask, Flask-SQLAlchemy, Flask-Login
- **Database**: SQLite
- **Vector store**: FAISS (`faiss-cpu`)
- **Embeddings**: `sentence-transformers` — `intfloat/multilingual-e5-base`
- **LLM**: Google Gemini (`google-generativeai`), used for both FAQ
  answering and order-tool routing via function calling
- **Doc parsing**: `pypdf` (PDF), built-in `json` module (JSON), plain read (TXT)

Why this stack: it's fully free/local for embeddings and vector search (no
extra hosted vector DB needed for a 3-hour build), SQLite needs zero setup,
and Gemini's function-calling API directly maps onto the "bot must decide
FAQ vs. order without the user picking" requirement without hand-written
intent classification.

---

## 4. Setup

```bash
git clone <this-repo-url>
cd hackathon-app

python3 -m venv venv
source venv/bin/activate       

pip install -r requirements.txt

cp .env.example .env

```

### Seed the admin account
```bash
export FLASK_APP=run.py
flask create-admin --email admin@example.com --password "a-strong-password"
```

### Run
```bash
python run.py
```
Visit `http://localhost:5000`. Sign up as a regular user to use the chat;
log in as the seeded admin to manage the knowledge base and see usage.

### Try it out
1. As admin: go to **Knowledge Base**, upload `sample_data/faq_knowledge_base.json`
   (or your own PDF/TXT/JSON), click **Ingest**, wait for status = done.
2. As a regular user: open **Chat**, try:
   - `"What is your return policy?"` → FAQ answer, grounded in the uploaded doc
   - `"I want to order 2 wireless mice"` → places an order, returns an order number
   - `"track my order ORD-XXXXXXXX"` → reports its status
   - `"cancel order ORD-XXXXXXXX"` → cancels it
   - `"what's the capital of France?"` → refusal (not in the knowledge base)
3. As admin: go to **Dashboard** to see token/cost totals, per-user usage,
   and drill into that user's specific chat to see per-message cost.

---

## 5. Project structure

```
hackathon-app/
├── app/
│   ├── __init__.py            # app factory
│   ├── models.py              # User, Document, Conversation, Message, Order
│   ├── cli.py                 # `flask create-admin`
│   ├── auth/routes.py         # signup, login, logout
│   ├── admin/routes.py        # KB upload/delete, usage dashboard, per-user/chat drill-down
│   ├── chat/routes.py         # multi-conversation chat UI + send endpoint
│   ├── assistant/
│   │   └── orchestrator.py    # Gemini function-calling: FAQ vs order routing, token/cost capture
│   ├── rag/
│   │   ├── model.py           # shared embedding-model singleton
│   │   ├── ingest.py          # pdf/txt/json extraction + chunk + embed + FAISS + retrieve()
│   │   └── store.py           # FAISS load/save/rebuild + threading.Lock wrapper
│   ├── templates/
│   └── static/{css,js}/
├── sample_data/
│   └── faq_knowledge_base.json
├── uploads/, vector_store/, instance/
├── config.py, requirements.txt, run.py
```

---

## 6. What's NOT included (per the assignment's scope)
- No real payment processing — `place_order` just records an `Order` row.
- Basic session-based auth only, no OAuth/SSO.

---

## 7. Demo video
[Add your screen-recording link here before submitting — YouTube/Drive, or
place the file in this repo, per the assignment's submission instructions.]
