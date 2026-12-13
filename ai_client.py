"""Small, dependency-free client for the AI assistant.

Reads the API key from environment variables (or a .env file next to this
file) and talks to one of: Anthropic (Claude), OpenAI or Google Gemini.

    ANTHROPIC_API_KEY=...   -> Claude   (default model: claude-sonnet-5-5)
    OPENAI_API_KEY=...      -> OpenAI   (default model: gpt-4o-mini)
    GEMINI_API_KEY=...      -> Gemini   (default model: gemini-2.5-flash)

Optional:
    AI_PROVIDER = anthropic | openai | gemini   (force one when several keys exist)
    AI_MODEL    = model name override
    AI_BASE_URL = custom API base URL (proxy / testing)
"""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def load_dotenv(path):
    """Minimal .env loader (KEY=VALUE per line). Real environment wins."""

    path = Path(path)

    if not path.exists():
        return

    for line in path.read_text(encoding="utf-8-sig").splitlines():

        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, _, value = line.partition("=")

        key = key.strip()
        value = value.strip().strip('"').strip("'")

        if key and value and key not in os.environ:
            os.environ[key] = value


load_dotenv(Path(__file__).resolve().parent / ".env")


class AIError(Exception):
    pass


DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.5-flash",
}


def _key(provider):

    if provider == "anthropic":
        return os.environ.get("ANTHROPIC_API_KEY", "").strip()

    if provider == "openai":
        return os.environ.get("OPENAI_API_KEY", "").strip()

    if provider == "gemini":
        return (
            os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )

    return ""


def provider_name():
    """Which provider will be used, or '' when no API key is configured."""

    forced = os.environ.get("AI_PROVIDER", "").strip().lower()

    if forced in DEFAULT_MODELS:
        return forced if _key(forced) else ""

    for name in ("anthropic", "openai", "gemini"):
        if _key(name):
            return name

    return ""


def ai_enabled():
    return bool(provider_name())


def model_name():

    provider = provider_name()

    return os.environ.get("AI_MODEL", "").strip() or DEFAULT_MODELS.get(
        provider, ""
    )


def _post(url, headers, payload, timeout=60):

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )

    try:

        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as error:

        detail = error.read().decode("utf-8", "ignore")[:400]

        raise AIError(f"HTTP {error.code}: {detail}") from error

    except (urllib.error.URLError, TimeoutError, OSError) as error:

        raise AIError(f"Network error: {error}") from error

    except json.JSONDecodeError as error:

        raise AIError("Invalid response from AI service") from error


def _clean_messages(messages):
    """Keep only user/assistant turns, start with user, alternate roles."""

    cleaned = []

    for item in messages:

        role = "assistant" if item.get("role") == "assistant" else "user"

        text = str(item.get("content", "")).strip()

        if not text:
            continue

        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] += "\n" + text
        else:
            cleaned.append({"role": role, "content": text})

    while cleaned and cleaned[0]["role"] != "user":
        cleaned.pop(0)

    return cleaned


def chat(system, messages, max_tokens=900, temperature=0.4):
    """Send a conversation and return the assistant's text."""

    provider = provider_name()

    if not provider:
        raise AIError("No API key configured")

    messages = _clean_messages(messages)

    if not messages:
        raise AIError("Empty conversation")

    model = model_name()

    base = os.environ.get("AI_BASE_URL", "").strip().rstrip("/")

    api_key = _key(provider)

    if provider == "anthropic":

        data = _post(
            (base or "https://api.anthropic.com") + "/v1/messages",
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system,
                "messages": messages,
            },
        )

        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        )

    elif provider == "openai":

        data = _post(
            (base or "https://api.openai.com") + "/v1/chat/completions",
            {"Authorization": "Bearer " + api_key},
            {
                "model": model,
                "temperature": temperature,
                "messages": [{"role": "system", "content": system}]
                + messages,
            },
        )

        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as error:
            raise AIError("Unexpected OpenAI response") from error

    else:  # gemini

        data = _post(
            (base or "https://generativelanguage.googleapis.com")
            + f"/v1beta/models/{model}:generateContent",
            {"x-goog-api-key": api_key},
            {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in messages
                ],
                "generationConfig": {
                    "temperature": temperature,
                    # Gemini 2.5 models spend part of this on "thinking".
                    "maxOutputTokens": max_tokens * 3,
                },
            },
        )

        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, TypeError) as error:
            raise AIError("Unexpected Gemini response") from error

    text = text.strip()

    if not text:
        raise AIError("AI returned an empty answer")

    return text
