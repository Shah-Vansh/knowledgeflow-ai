"""All settings, read from the environment or the one .env file at the repository root."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    ENVIRONMENT: str = "development"
    DATA_DIR: Path = ROOT_DIR / "data"          # SQLite database, Chroma index and uploaded PDFs

    # LLM (Groq)
    GROQ_API_KEY: str = ""
    LLM_MODEL: str = "openai/gpt-oss-20b"
    LLM_TIMEOUT_SECONDS: float = 60.0

    # Auth
    JWT_SECRET: str = ""                       # at least 32 random characters
    JWT_EXPIRE_MINUTES: int = 60
    PASSWORD_MIN_LENGTH: int = 10
    RATE_LIMIT_AUTH_PER_MINUTE: int = 10       # per address, for register and login
    RATE_LIMIT_CHAT_PER_MINUTE: int = 20       # per user, for chat messages

    # PDFs
    MAX_UPLOAD_MB: int = 20
    MAX_PDF_PAGES: int = 500
    OCR_ENABLED: bool = True          # read scanned pages (only a picture, no text) with OCR
    OCR_MAX_PAGES: int = 50           # OCR takes a few seconds a page, so big scans are refused
    OCR_DPI: int = 200
    OCR_MIN_TEXT_CHARS: int = 20      # a page with less text than this and a picture on it is treated as a scan
    OCR_MIN_CONFIDENCE: float = 0.5
    CHUNK_SIZE: int = 800                      # characters per chunk
    CHUNK_OVERLAP: int = 100

    # Retrieval
    TOP_K: int = 5
    MAX_DISTANCE: float = 0.75                 # cosine distance; farther chunks are not used (without the reranker)
    RETRIEVAL_MODE: str = "hybrid"             # "hybrid" (vector + keyword) or "vector"
    RETRIEVAL_CANDIDATES: int = 10             # best fused candidates that the reranker reads
    RERANKER_MODEL: str = "Xenova/ms-marco-MiniLM-L-6-v2"   # cross-encoder; empty turns reranking off
    # Without attachments a passage is kept if the reranker is confident OR it is very close in
    # meaning. Both values were tuned with scripts/evaluate.py; check them again with your own PDFs.
    RERANK_MIN_SCORE: float = -8.0
    CLOSE_DISTANCE: float = 0.65
    RETRIEVAL_WARM_UP: bool = True             # load the reranker and build the keyword index at start-up

    # Token limits (estimated as characters / 4)
    MAX_MESSAGE_TOKENS: int = 1000             # a longer chat message is refused with 413
    MAX_CONTEXT_TOKENS: int = 3000             # retrieved PDF passages + @ references
    MAX_TOOL_RESULT_TOKENS: int = 1500         # one tool result
    MAX_REFERENCE_TOKENS: int = 1200           # one @ reference

    # Conversation memory
    HISTORY_MESSAGES: int = 6                  # recent messages sent with each question
    MAX_TOOL_ROUNDS: int = 3                   # tool calls per message (one at a time)
    MAX_REFERENCES: int = 5                    # @ references per message

    # Google (Gmail / Docs / Sheets) through the MCP server
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/google/callback"
    MCP_SERVER_URL: str = "http://127.0.0.1:8001/mcp"
    MCP_SHARED_SECRET: str = ""                # the app and the MCP server must share it
    MCP_TIMEOUT_SECONDS: float = 30.0

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.DATA_DIR / 'app.db').as_posix()}"

    @property
    def google_configured(self) -> bool:
        return bool(self.GOOGLE_CLIENT_ID and self.GOOGLE_CLIENT_SECRET)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
