# KnowledgeFlow: resume notes

Everything here can be checked against the repository.

## Resume entry

**KnowledgeFlow: chat with your PDFs, Gmail and Google Docs** · *Personal project* · [github.com/Shah-Vansh/knowledgeflow-ai](https://github.com/Shah-Vansh/knowledgeflow-ai)
*Python, FastAPI, ChromaDB, SQLite, Groq LLM, Model Context Protocol (MCP), Google APIs, JavaScript*

- Built a retrieval-augmented generation (RAG) app that answers questions from a user's own PDFs with page-level sources, using ChromaDB vector search filtered per user and per attached document.
- Added conversation memory: recent messages plus an LLM-maintained running summary, follow-up questions rewritten into standalone search queries, and LLM-generated chat titles.
- Wrote an MCP server exposing Gmail and Google Docs as tools (search, read, draft, create, edit, with Markdown tables converted to Docs formatting) and Docs, Sheets and emails as MCP resources for `@` references.
- Connected Google accounts with OAuth 2.0 and PKCE, storing tokens encrypted; the LLM can only call allow-listed tools, one at a time, with token budgets on messages, context and tool results.
- Secured the API with Argon2id passwords, JWTs, per-user data isolation, login lockout, rate limits, prompt-injection fencing and a strict Content-Security-Policy; logged every request's LLM and tool calls; covered by 69 automated tests and GitHub Actions CI.

## One-liner

> RAG chat over private PDFs plus Gmail and Google Docs through a custom MCP server (FastAPI · ChromaDB · Groq · MCP).

## Numbers

| Metric | Value |
|---|---|
| API routes | 23 |
| MCP tools / resource templates | 7 / 6 |
| Automated tests | 69 (no keys or network needed) |
| Code | about 2,750 lines of Python, 780 lines of HTML, CSS and JavaScript |

## Skills shown

RAG, vector search, embeddings, chunking, conversation memory, LLM tool calling, Model Context
Protocol (tools and resources), OAuth 2.0 with PKCE, Google Workspace APIs, FastAPI, SQLAlchemy,
JWT, Argon2id, prompt-injection defence, pytest, GitHub Actions.
