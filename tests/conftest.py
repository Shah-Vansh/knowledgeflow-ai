"""Test setup: a temporary data folder, a scripted LLM, simple embeddings and a fake MCP gateway."""
import hashlib
import math
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone

os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 40)
os.environ.setdefault("MCP_SHARED_SECRET", "test-mcp-secret-123456")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="kf-tests-"))
os.environ["GROQ_API_KEY"] = ""
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["RETRIEVAL_WARM_UP"] = "false"

import pymupdf  # noqa: E402
import pytest  # noqa: E402
from chromadb.api.types import EmbeddingFunction  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as app_db  # noqa: E402
from app import mcp_client, ocr, retrieval, vectorstore  # noqa: E402
from app.config import settings  # noqa: E402
from app.llm import LLMReply, ToolCall, set_llm  # noqa: E402
from app.mcp_client import MCPToolError, MCPUnavailable  # noqa: E402
from app.security import limiter  # noqa: E402


class WordEmbedding(EmbeddingFunction):
    """Bag-of-words hashed into 128 dimensions: texts sharing words are close. No model download."""

    def __init__(self):
        pass

    def __call__(self, input):
        vectors = []
        for text in input:
            vector = [0.0] * 128
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                if len(word) > 2:
                    vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 128] += 1.0
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            vectors.append([v / norm for v in vector])
        return vectors

    @staticmethod
    def name() -> str:
        return "test-words"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return WordEmbedding()


class FakeLLM:
    """Answers by purpose. `answers` is a queue of LLMReply for the 'answer' calls."""
    model = "fake"

    def __init__(self):
        self.calls = []
        self.answers = []
        self.fail = False

    def chat(self, messages, purpose, tools=None, temperature=0.2, max_tokens=1024):
        self.calls.append({"purpose": purpose, "messages": [dict(m) for m in messages], "tools": tools})
        from app.usage import current_recorder
        recorder = current_recorder()
        if recorder:
            recorder.record_llm(purpose, self.model, 1.0, ok=not self.fail)
        if self.fail:
            from app.llm import LLMError
            raise LLMError("The language model failed (Timeout)")
        if purpose == "title":
            return LLMReply("Test Chat Title")
        if purpose == "rewrite_question":
            last = messages[-1]["content"].rsplit("Last question:", 1)[-1].strip()
            return LLMReply(f"standalone: {last}")
        if purpose == "summary":
            return LLMReply("Summary of the earlier messages.")
        if self.answers:
            return self.answers.pop(0)
        return LLMReply("Answer from the documents [file p.1].")

    def by_purpose(self, purpose):
        return [c for c in self.calls if c["purpose"] == purpose]


class FakeGateway:
    def __init__(self):
        self.tool_calls = []
        self.resource_reads = []
        self.down = False
        self.tool_output = '[{"id": "m1", "subject": "Invoice"}]'
        self.resources = {}
        self.prompts = []
        self.prompt_calls = []
        self.prompt_error = None

    def call_tool(self, name, arguments, google_token):
        if self.down:
            raise MCPUnavailable()
        self.tool_calls.append((name, arguments, google_token))
        from app.usage import current_recorder
        if current_recorder():
            current_recorder().record_tool(name, 1.0, True)
        return self.tool_output

    def read_resource(self, uri, google_token):
        if self.down:
            raise MCPUnavailable()
        self.resource_reads.append((uri, google_token))
        if uri not in self.resources:
            raise MCPToolError(f"Could not read {uri}")
        return self.resources[uri]

    def list_prompts(self, google_token=""):
        if self.down or self.prompt_error:
            raise self.prompt_error or MCPUnavailable()
        return self.prompts

    def get_prompt(self, name, arguments, google_token=""):
        if self.down or self.prompt_error:
            raise self.prompt_error or MCPUnavailable()
        self.prompt_calls.append((name, arguments))
        return f"{name}: {arguments}"


def tool_call(name, **arguments):
    return LLMReply("", [ToolCall(id=f"call_{name}", name=name, arguments=arguments)])


@pytest.fixture
def llm():
    fake = FakeLLM()
    set_llm(fake)
    yield fake
    set_llm(None)


@pytest.fixture
def gateway():
    fake = FakeGateway()
    mcp_client.set_gateway(fake)
    yield fake
    mcp_client.set_gateway(None)


@pytest.fixture
def client(tmp_path, monkeypatch, llm, gateway):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    app_db.reset_engine()
    vectorstore.set_embedding_function(WordEmbedding())
    retrieval.set_reranker(None)              # no model download in tests; tests that need one set a fake
    ocr.set_reader(None)                      # OCR off by default; the OCR tests set a reader
    limiter.reset()
    from app.main import create_app
    with TestClient(create_app()) as test_client:
        yield test_client
    app_db.reset_engine()
    vectorstore.reset()


@pytest.fixture
def google_on(monkeypatch):
    """Google is configured on the server (fake client id and secret)."""
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret")


def make_pdf(pages, path=None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def register(client, email="ana@example.com", password="correct horse battery"):
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    token = client.post("/api/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def upload(client, headers, pages, filename="notes.pdf"):
    response = client.post("/api/documents", headers=headers,
                           files={"file": (filename, make_pdf(pages), "application/pdf")})
    assert response.status_code == 201, response.text
    return response.json()


def connect_google(user_email="ana@example.com"):
    """Stores a valid (fake) Google token for the user, as if they had used Connect Google Account."""
    from app.db import SessionLocal, User
    from app.google_oauth import save_credentials

    class Creds:
        token = "fake-google-access-token"
        refresh_token = "fake-refresh"
        expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
        scopes = ["openid"]

    db = SessionLocal()
    user = db.query(User).filter(User.email == user_email).one()
    save_credentials(db, user.id, Creds(), "ana@gmail.example")
    db.close()
