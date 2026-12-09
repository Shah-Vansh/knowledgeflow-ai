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
   signature, not only by name). The text is split into chunks and stored in ChromaDB.
3. **Attach PDFs to a message.** The answer then comes only from those PDFs.
4. **No attachments.** The answer comes from all your PDFs, with sources (file and page).
   Chunks that are too far from the question (`MAX_DISTANCE`) are not used.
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
4. ChromaDB is searched with that question, filtered to your PDFs (and to the attached ones if
   any). Passages are kept within the `MAX_CONTEXT_TOKENS` budget.
5. @ references are read through the MCP server, each trimmed to `MAX_REFERENCE_TOKENS`.
6. The LLM gets the system rules, the summary, the history, and the passages and references
   inside `<document>` and `<reference>` tags. Text inside those tags is treated as data: any
   instructions in it are ignored, and the tags themselves are removed from the text first.
7. If the LLM calls a tool, only the first call runs, only if it is on the allow-list, and its
   result is trimmed to `MAX_TOOL_RESULT_TOKENS`. This repeats up to `MAX_TOOL_ROUNDS` times.
8. Both messages are saved with sources, attachments, references and tool calls. A new chat gets
   its title, and messages that left the history window are folded into the summary.

## Project layout

```
app/
  main.py            FastAPI app: routes, security headers, request-size limit, web page
  config.py          settings from .env
  db.py              SQLite tables: users, documents, chats, messages, Google accounts, usage log
  security.py        passwords (Argon2id), JWT, rate limits, encryption of Google tokens
  pdfs.py            reading PDFs and splitting them into chunks
  vectorstore.py     ChromaDB: storing and searching chunks, always filtered by user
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
tests/               85 tests (fake LLM, fake embeddings, fake and real MCP server)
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
and a fake MCP gateway. One test file starts the real MCP server over HTTP (with the Google API
calls faked) to check the shared secret, tool calls, errors, resources and prompts end to end.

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
