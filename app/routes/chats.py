"""Chats: create, list, open, rename, delete, and send a message (the RAG answer)."""
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.chat_engine import MessageTooLong, NotFound, answer_message
from app.config import settings
from app.db import iso, Chat, Message, User, utcnow, get_db
from app.google_oauth import GoogleNotConfigured, GoogleNotConnected
from app.llm import LLMError
from app.mcp_client import MCPToolError, MCPUnavailable
from app.references import ReferenceError
from app.security import current_user, rate_limit
from app.usage import track

router = APIRouter(prefix="/api/chats", tags=["chats"])
logger = logging.getLogger(__name__)


class ChatCreate(BaseModel):
    title: str = Field(default="New chat", max_length=120)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class PickedReference(BaseModel):
    uri: str = Field(max_length=300)
    title: str = Field(default="", max_length=200)


class MessageIn(BaseModel):
    # The real limit is MAX_MESSAGE_TOKENS (413); this only stops absurd bodies early.
    content: str = Field(min_length=1, max_length=50_000)
    document_ids: List[int] = Field(default_factory=list, max_length=50)
    references: List[PickedReference] = Field(default_factory=list, max_length=20)


def _chat_out(chat: Chat) -> dict:
    return {"id": chat.id, "title": chat.title, "created_at": iso(chat.created_at),
            "updated_at": iso(chat.updated_at)}


def _message_out(message: Message) -> dict:
    return {"id": message.id, "role": message.role, "content": message.content,
            "sources": message.sources or [], "attachments": message.attachments or [],
            "references": message.references or [], "tool_calls": message.tool_calls or [],
            "created_at": iso(message.created_at)}


def _owned(db: Session, user: User, chat_id: int) -> Chat:
    chat = db.get(Chat, chat_id)
    if chat is None or chat.user_id != user.id:
        raise HTTPException(status_code=404, detail="Chat not found")
    return chat


@router.post("", status_code=201)
def create_chat(body: ChatCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    chat = Chat(user_id=user.id, title=" ".join(body.title.split()) or "New chat")
    db.add(chat)
    db.commit()
    return _chat_out(chat)


@router.get("")
def list_chats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Chat).filter(Chat.user_id == user.id).order_by(Chat.updated_at.desc(), Chat.id.desc()).all()
    return [_chat_out(c) for c in rows]


@router.get("/{chat_id}")
def open_chat(chat_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    chat = _owned(db, user, chat_id)
    return {**_chat_out(chat), "summary": chat.summary, "messages": [_message_out(m) for m in chat.messages]}


@router.patch("/{chat_id}")
def rename_chat(chat_id: int, body: ChatRename, user: User = Depends(current_user), db: Session = Depends(get_db)):
    chat = _owned(db, user, chat_id)
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="The title is empty")
    chat.title = title
    chat.title_generated = True                 # a renamed chat keeps the user's title
    db.commit()
    return _chat_out(chat)


@router.delete("/{chat_id}", status_code=204)
def delete_chat(chat_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_owned(db, user, chat_id))
    db.commit()


@router.post("/{chat_id}/messages")
def send_message(chat_id: int, body: MessageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Answers from attached PDFs (or all PDFs), @ references and Google tools, then saves both messages."""
    rate_limit(f"chat:{user.id}", settings.RATE_LIMIT_CHAT_PER_MINUTE)
    chat = _owned(db, user, chat_id)
    with track("POST /api/chats/{id}/messages", user.id):
        try:
            result = answer_message(db, user, chat, body.content, body.document_ids,
                                    [r.model_dump() for r in body.references])
        except MessageTooLong as exc:
            raise HTTPException(status_code=413, detail=str(exc))
        except NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (GoogleNotConnected, GoogleNotConfigured) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except MCPUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except MCPToolError as exc:
            raise HTTPException(status_code=400, detail=f"Google returned an error: {str(exc)[:300]}")
        except (ReferenceError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except LLMError as exc:
            logger.warning("LLM call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc))
    return {"chat": _chat_out(chat), "user_message": _message_out(result.user_message),
            "assistant_message": _message_out(result.assistant_message)}
