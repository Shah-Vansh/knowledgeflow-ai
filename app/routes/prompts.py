"""The / commands in the chat box. They are the MCP server's prompts, listed and filled in through MCP."""
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field, field_validator

from app.db import User
from app.mcp_client import MCPToolError, MCPUnavailable, get_gateway
from app.security import current_user, rate_limit

router = APIRouter(prefix="/api", tags=["prompts"])


class PromptArguments(BaseModel):
    arguments: Dict[str, str] = Field(default_factory=dict)

    @field_validator("arguments")
    @classmethod
    def small(cls, value: Dict[str, str]) -> Dict[str, str]:
        if len(value) > 10:
            raise ValueError("Too many arguments")
        for key, text in value.items():
            if len(key) > 40 or len(text) > 500:
                raise ValueError("Each argument can be at most 500 characters")
        return {key: text.strip() for key, text in value.items()}


@router.get("/prompts")
def list_prompts(user: User = Depends(current_user)):
    rate_limit(f"prompts:{user.id}", 60)
    try:
        return get_gateway().list_prompts()
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except MCPToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300])


@router.post("/prompts/{name}")
def use_prompt(body: PromptArguments, name: str = Path(..., pattern="^[a-z][a-z0-9_]{0,39}$"),
               user: User = Depends(current_user)):
    """Returns the filled-in text. The page puts it in the chat box so the user can read it before sending."""
    rate_limit(f"prompts:{user.id}", 60)
    try:
        text = get_gateway().get_prompt(name, body.arguments)
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except MCPToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300])
    if not text:
        raise HTTPException(status_code=400, detail=f"The /{name} command gave no text")
    return {"text": text}
