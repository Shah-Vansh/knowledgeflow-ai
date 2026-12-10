# KnowledgeFlow

A simple, complete RAG (retrieval-augmented generation) app: upload PDFs and chat with them, with
sources for every answer. It can also search and read your Gmail, read Google Sheets, and read,
create and edit Google Docs through an MCP server.

Stack: FastAPI, SQLite (SQLAlchemy), ChromaDB, PyMuPDF, Groq (`openai/gpt-oss-20b`), the MCP
Python SDK, Google APIs, and a single-page web UI in plain HTML, CSS and JavaScript.

The earlier, much larger version of this project (PostgreSQL, Next.js, labs, knowledge graph,
agent, evaluation) is kept at the git tag `v1-full`.

## Features

1. **Accounts.** Register, log in (JWT) and delete your account. Deleting it removes your PDFs,
   their chunks, chats, Google connection and usage log. When Google is set up you can also use
   **Continue with Google**: it signs you in (or creates your account) with your verified Google
   email and connects Gmail and Docs in the same step. Accounts made this way have no password;
   to delete one you type your email to confirm.
2. **PDFs.** Upload PDFs, then list, view and delete them. Only PDFs are accepted (checked by file
   signature, not only by name). The text is split into chunks and stored in ChromaDB. Scanned
   PDFs work too: pages that are only a picture are read with OCR (see below).
3. **Attach PDFs to a message.** The answer then comes only from those PDFs.
4. **No attachments.** The answer comes from all your PDFs, with sources (file and page).
   Passages are found with **hybrid search** (meaning + exact words) and ordered by a
   **reranker**; weak matches are not used (see "How passages are found" below).
5. **Multiple chats.** Create, list, open, rename and delete them.
6. **Continue a chat.** Follow-up questions use the last few messages plus a running summary of
   the older ones. A follow-up such as "when was it built?" is rewritten into a full question
   before searching the PDFs.
7. **Chat titles.** The LLM names each new chat after its first message.
8. **Gmail tools (MCP).** Search emails, read an email, create a draft (drafts are never sent).
9. **Google Docs tools (MCP).** Search docs by title, read them, create them and edit them.
   Markdown, including tables, becomes real Google Docs formatting.
10. **@ references (MCP resources).** Type `@` (or click the @ button) to pick a Google Doc, Sheet or
    email. Pasted Docs or Sheets links work too. Up to 5 per message.
    - The picker searches the MCP resources `gdocs://search/{query}`, `gsheets://search/{query}`
      and `gmail://search/{query}`.
    - Each picked item is a resource URI (`gdocs://documents/{id}`,
      `gsheets://spreadsheets/{id}` or `gmail://messages/{id}`). Its content is read through the
      MCP server and given to the LLM directly, so no tool call is needed to read it.
11. **Connect Google Account** from the UI. If Google isn't connected, or the MCP server is down,
    you get a clear error instead of a made-up answer.
12. **Safe tool use.** The LLM can only call the 7 tools on an allow-list, and only one tool runs at
    a time (at most `MAX_TOOL_ROUNDS` per message).
13. **Token limits.** A message that is too long is rejected with 413. PDF context, @ references
    and tool results are trimmed to fit the model.
14. **Usage log.** Every chat request is saved with its duration, success or failure, and each LLM
    and tool call (purpose, time, tokens). You can see your own log in the UI.
15. **Web UI** at `app/frontend/index.html` (served by the API at `/`), plus an optional terminal
    chat: `python -m scripts.chat_cli`.
16. **/ commands (MCP prompts).** Type `/` at the start of the chat box (or click the / button) to
    pick a ready-made request: `/summarize`, `/keypoints`, `/explain`, `/compare`, `/quiz`, `/email`,
    `/doc` and `/inbox`. They are prompts on the MCP server: the app lists them with `prompts/list`,
    asks for their arguments, fills them in with `prompts/get` and puts the text in the chat box so
    you can read or change it before sending. They work without a Google account; `/email`, `/doc`
    and `/inbox` then use the Google tools when sent.

## How a message is answered

1. The message is checked: not empty, under `MAX_MESSAGE_TOKENS` (else 413), attached PDFs belong
   to you, at most 5 @ references.
2. Recent messages (`HISTORY_MESSAGES`) and the chat's running summary are loaded.
3. If the chat has history, the LLM rewrites the question so it stands on its own.
4. Your PDFs (or only the attached ones) are searched with that question: hybrid search, then the
   reranker (next section). Passages are kept within the `MAX_CONTEXT_TOKENS` budget.
5. @ references are read through the MCP server, each trimmed to `MAX_REFERENCE_TOKENS`.
6. The LLM gets the system rules, the summary, the history, and the passages and references
   inside `<document>` and `<reference>` tags. Text inside those tags is treated as data: any
   instructions in it are ignored, and the tags themselves are removed from the text first.
7. If the LLM calls a tool, only the first call runs, only if it is on the allow-list, and its
   result is trimmed to `MAX_TOOL_RESULT_TOKENS`. This repeats up to `MAX_TOOL_ROUNDS` times.
8. Both messages are saved with sources, attachments, references and tool calls. A new chat gets
   its title, and messages that left the history window are folded into the summary.

## How passages are found (hybrid search + reranker)

1. **Vector search** (ChromaDB, `all-MiniLM-L6-v2` embeddings) finds chunks with the same
   *meaning* as the question, even in other words.
2. **Keyword search** (SQLite FTS5, BM25 ranking, `keywords.db`) finds chunks with the same
   *words*: names, numbers and codes such as `E-203` or `TRV-220` that embeddings often blur.
   Common words ("the", "what", "please") are ignored.
3. **Reciprocal Rank Fusion** merges the two lists (20 candidates each); passages found by both
   rise to the top.
4. **Reranker**: a cross-encoder (`Xenova/ms-marco-MiniLM-L-6-v2`, ONNX via `fastembed`, runs
   locally, downloaded once to `data/models`) reads the question together with each of the best
   10 candidates and scores how well the passage answers it. The best `TOP_K` are kept.
5. **Filtering** (only when no PDFs are attached): a passage is used if the reranker score is at
   least `RERANK_MIN_SCORE` *or* it is very close in meaning (`CLOSE_DISTANCE`). Unrelated
   questions then get no passages, so the answer says it doesn't know instead of guessing.

If the reranker can't load, the app keeps working with hybrid search alone. Settings in `.env`:
`RETRIEVAL_MODE` (`hybrid` or `vector`), `RETRIEVAL_CANDIDATES`, `RERANKER_MODEL` (empty turns
it off), `RERANK_MIN_SCORE`, `CLOSE_DISTANCE`. PDFs uploaded before hybrid search existed are added
to the keyword index automatically when the app starts.

## Scanned PDFs (OCR)

A page with almost no text but with a picture on it is treated as a scan. It is rendered at
`OCR_DPI` (200) and read with RapidOCR (ONNX text detection and recognition models that come
with the `rapidocr-onnxruntime` package, so nothing extra is downloaded and no Tesseract install is
needed). Pages that already have text are not sent to OCR, so normal PDFs are as fast as before.

- About 4 to 6 seconds per scanned page on a 4-core CPU; the upload response says how many pages
  were read with OCR (`ocr_pages`).
- A PDF with more than `OCR_MAX_PAGES` (50) scanned pages is refused instead of blocking for minutes.
- Works best with scans of 150 dpi or more; very low-resolution scans can lose spaces between words.
- `OCR_ENABLED=false` turns it off; scans are then refused with a clear message.

## Evaluation

`eval/` holds six made-up documents (policies, a router manual, a quarterly report, a lab safety
guide) and 55 questions: 32 reworded ("How much money do I get for food abroad?"), 17 exact
("What does error E-203 mean?") and 6 that the documents can't answer. Each answerable question
names the file and page that hold the answer.

```
python -m scripts.evaluate              # retrieval only, no API key needed
python -m scripts.evaluate --answers    # also asks the LLM and checks the answers
python -m scripts.evaluate --details    # lists every miss
```

Results on a 4-core laptop CPU (k = 5):

| Search | Hit@1 | Hit@5 | MRR | Exact questions | Unanswerable rejected | Time per question |
|---|---|---|---|---|---|---|
| Vector only (before) | 80% | 90% | 0.85 | 76% | 67% | 0.56 s |
| Hybrid | 90% | 100% | 0.93 | 100% | 50% | 0.55 s |
| **Hybrid + reranker (now)** | **96%** | **98%** | **0.97** | **100%** | **83%** | 1.5 s |

- Hit@1: the right page is the first passage. Hit@5: it is among the passages the LLM gets.
  MRR: mean reciprocal rank (1.0 = always first).
- Vector search alone missed questions about names and terms ("Who is Daniel Okafor?",
  "What is PeopleHub?"), and the LLM then answered "I don't know". Keyword search finds them.
- The reranker puts the right page first more often and drops unrelated passages.
- `RERANK_MIN_SCORE` and `CLOSE_DISTANCE` were chosen with this set; check them again with your
  own documents. Most of the extra time is the reranker on CPU; a server CPU is much faster.

## Project layout

```
app/
  main.py            FastAPI app: routes, security headers, request-size limit, web page
  config.py          settings from .env
  db.py              SQLite tables: users, documents, chats, messages, Google accounts, usage log
  security.py        passwords (Argon2id), JWT, rate limits, encryption of Google tokens
  pdfs.py            reading PDFs and splitting them into chunks
  ocr.py             reading scanned pages with RapidOCR
  vectorstore.py     ChromaDB: storing and searching chunks by meaning, always filtered by user
  keyword_index.py   SQLite FTS5: searching the same chunks by exact words (BM25)
  retrieval.py       hybrid search (rank fusion) and the cross-encoder reranker
  chat_engine.py     one chat turn (memory, retrieval, references, tools, title, summary)
  llm.py             Groq client; every call is recorded in the usage log
  mcp_client.py      MCP client (tools, resources, prompts) and the tool allow-list
  google_oauth.py    Connect Google Account (OAuth 2.0 with PKCE) and token refresh
  references.py      @ references: URIs, pasted links, search URIs
  tokens.py          token estimate and trimming
  usage.py           usage log
  routes/            auth, documents, chats, google (and @ search), prompts (/ commands), usage
  frontend/          index.html, app.js, style.css
mcp_server/
  google_server.py   the MCP server: 7 tools, 6 resource templates and 8 prompts
  google_api.py      Gmail, Docs, Drive and Sheets calls
  markdown_docs.py   Markdown to Google Docs formatting, and back
scripts/
  chat_cli.py        terminal chat
  scan_secrets.py    checks the repository for committed secrets
  evaluate.py        retrieval and answer evaluation on the eval set
eval/
  corpus/            six made-up documents (become PDFs when the evaluation runs)
  questions.jsonl    55 questions with the file and page that answer them
tests/               103 tests (fake LLM, fake embeddings, fake and real MCP server)
```

## Setup

Requires Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate            (Windows)   or   source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            (Windows)   or   cp .env.example .env
```

Fill in `.env`:

- `GROQ_API_KEY`: from console.groq.com.
- `JWT_SECRET`: at least 32 random characters. Generate one with
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

Start the app:

```
uvicorn app.main:app --port 8000
```

Open http://localhost:8000, register, upload a PDF and ask a question. The first upload downloads
ChromaDB's small embedding model (about 80 MB) once. Your data is stored in the `data/` folder.

Terminal chat (with the app running):

```
python -m scripts.chat_cli
```

## Google setup (Gmail, Docs, Sheets)

This is optional; without it the PDF chat works and the Google features say they aren't set up.

1. Go to console.cloud.google.com and create a project (or pick one).
2. Under **APIs & Services > Library**, enable: Gmail API, Google Docs API, Google Drive API and
   Google Sheets API.
3. Under **APIs & Services > OAuth consent screen**: choose **External**, fill in the app name and
   your email, and add yourself under **Test users**. While the app is in testing, only test users
   can connect.
4. Under **APIs & Services > Credentials**: **Create credentials > OAuth client ID**, type
   **Web application**. Add this **Authorized redirect URI**:
   `http://localhost:8000/api/google/callback`
5. Copy the client ID and client secret into `.env` as `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`. Set `MCP_SHARED_SECRET` to a new random value (at least 16
   characters). Keep these only in `.env`, which git ignores.
6. Start the MCP server in a second terminal, then restart the app:

   ```
   python -m mcp_server.google_server
   uvicorn app.main:app --port 8000
   ```

7. Open the app at `http://localhost:8000` (not 127.0.0.1, so you come back to the same address).
   Click **Continue with Google** on the sign-in page, or sign in with email and click
   **Connect Google Account**, and approve. Then ask, for example, "find my
   emails about the invoice", "create a Google Doc with a table of these results", or type `@` to
   pick a document.

Permissions asked for: read Gmail and create drafts (never send), read and edit Google Docs, read
Google Sheets, and see file names in Drive (to search by title).

## Tests

```
python -m pytest -q
python scripts/scan_secrets.py
```

The tests need no API keys or network: they use a scripted LLM, a simple word-based embedding,
a fake reranker and a fake MCP gateway. One test file starts the real MCP server over HTTP (with the Google API
calls faked) to check the shared secret, tool calls, errors, resources and prompts end to end.
One OCR test runs the real OCR engine on a scanned page.

**CI:** GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the whole test
suite and the secret scan on Python 3.11 for every push to `main` and every pull request. The job
has read-only access to the repository and needs no secrets. Results are on the repository's
Actions tab.

## Security

- Passwords are hashed with Argon2id. Login answers the same way for a wrong password and an
  unknown email, and an email is locked for a while after 10 failed logins.
- JWTs use HS256 with an explicit algorithm and expire after `JWT_EXPIRE_MINUTES`. "Log out
  everywhere" and account deletion invalidate old tokens.
- Every PDF, chat, message and usage row belongs to one user. Other users' items answer 404, and
  ChromaDB searches are always filtered by user id.
- Uploads: PDF signature check, size and page limits, safe file names, duplicate detection.
- Google tokens are stored encrypted (Fernet, key derived from `JWT_SECRET`) and refreshed when
  needed. The MCP server stores nothing; it only accepts requests that carry `MCP_SHARED_SECRET`
  and listens on 127.0.0.1 only.
- Prompt-injection defence: retrieved and referenced text is fenced and treated as data, and the
  LLM can only use allow-listed tools, one at a time.
- Strict Content-Security-Policy (no inline scripts), `X-Frame-Options: DENY`, `nosniff`,
  `no-referrer`, request-size limit, and errors that never show internal details.
- Rate limits on registration, login and chat messages.
