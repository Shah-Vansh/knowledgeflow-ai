"""Token budgets. Tokens are estimated as characters / 4 (close enough for English text)."""
import math

CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text or "") / CHARS_PER_TOKEN)


def trim_to_tokens(text: str, max_tokens: int, marker: str = "\n[... trimmed to fit the model ...]") -> str:
    """Cut `text` so it fits in `max_tokens`, marking the cut so the LLM knows something is missing."""
    text = text or ""
    limit = max_tokens * CHARS_PER_TOKEN
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(marker))].rstrip() + marker
