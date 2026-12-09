"""The LLM (Groq). Every call is recorded in the current request's usage log."""
import json
import time
from dataclasses import dataclass, field
from typing import List, Optional

from app.config import settings
from app.usage import current_recorder


class LLMError(RuntimeError):
    pass


NO_EXTRA_TOOLS = ("You have no browser, search or other built-in tools. Only the tools listed in this request "
                  "exist (maybe none). Answer in plain text from the material above.")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)


class LLMProvider:
    model = "unknown"

    def chat(self, messages: List[dict], purpose: str, tools: Optional[List[dict]] = None,
             temperature: float = 0.2, max_tokens: int = 1024) -> LLMReply:
        raise NotImplementedError


def _parse_arguments(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class GroqLLM(LLMProvider):
    def __init__(self):
        if not settings.GROQ_API_KEY:
            raise LLMError("GROQ_API_KEY is not set")
        from groq import Groq

        self.client = Groq(api_key=settings.GROQ_API_KEY, timeout=settings.LLM_TIMEOUT_SECONDS)
        self.model = settings.LLM_MODEL

    def chat(self, messages, purpose, tools=None, temperature=0.2, max_tokens=1024):
        kwargs = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if self.model.startswith("openai/gpt-oss"):
            kwargs["reasoning_effort"] = "low"     # reasoning tokens count toward max_tokens; keep them few
        if tools:
            kwargs.update(tools=tools, tool_choice="auto", parallel_tool_calls=False)   # one tool at a time
        started = time.perf_counter()
        recorder = current_recorder()
        # gpt-oss sometimes calls a built-in tool we never offered (e.g. "browser.search"), mostly when the
        # question has no matching material, and Groq rejects the reply with tool_use_failed. Retry up to
        # twice: first with a system note to answer in plain text, then with the note on the question too.
        attempts = [list(messages),
                    list(messages) + [{"role": "system", "content": NO_EXTRA_TOOLS}],
                    _with_note_on_last_user_turn(messages)]
        try:
            for number, attempt in enumerate(attempts):
                kwargs["messages"] = attempt
                try:
                    response = self.client.chat.completions.create(**kwargs)
                    break
                except Exception as exc:
                    if "tool_use_failed" not in str(exc) or number == len(attempts) - 1:
                        raise
                    if recorder:
                        recorder.record_llm(purpose, self.model, (time.perf_counter() - started) * 1000, ok=False)
                    started = time.perf_counter()
        except Exception as exc:
            if recorder:
                recorder.record_llm(purpose, self.model, (time.perf_counter() - started) * 1000, ok=False)
            raise LLMError(f"The language model failed ({type(exc).__name__})") from exc

        usage = getattr(response, "usage", None)
        if recorder:
            recorder.record_llm(purpose, self.model, (time.perf_counter() - started) * 1000, ok=True,
                                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                                completion_tokens=getattr(usage, "completion_tokens", 0) or 0)
        message = response.choices[0].message
        calls = [ToolCall(id=c.id, name=c.function.name, arguments=_parse_arguments(c.function.arguments))
                 for c in (message.tool_calls or [])]
        return LLMReply(content=(message.content or "").strip(), tool_calls=calls)


def _with_note_on_last_user_turn(messages) -> list:
    """The messages with the plain-text note added to the last user message as well."""
    result = list(messages) + [{"role": "system", "content": NO_EXTRA_TOOLS}]
    for index in range(len(result) - 1, -1, -1):
        if result[index].get("role") == "user" and isinstance(result[index].get("content"), str):
            result[index] = {**result[index], "content": f"{result[index]['content']}\n\n({NO_EXTRA_TOOLS})"}
            break
    return result


_provider: Optional[LLMProvider] = None


def get_llm() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = GroqLLM()
    return _provider


def set_llm(provider: Optional[LLMProvider]) -> None:
    """Swap the provider (tests use a scripted fake)."""
    global _provider
    _provider = provider
