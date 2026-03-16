"""Shared Ollama LLM wrapper using the native /api/chat endpoint."""

import asyncio

import httpx


OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "qwen3:32b"


async def chat(
    system_prompt: str,
    messages: list[dict[str, str]],
    model: str = OLLAMA_MODEL,
    max_retries: int = 2,
) -> str:
    """Send a chat request to Ollama and return the full response text.

    Args:
        system_prompt: The system prompt providing context.
        messages: List of {"role": "user"|"assistant", "content": "..."} dicts.
        model: Ollama model name.
        max_retries: Number of retries on failure.

    Returns:
        The assistant's response text.
    """
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            *messages,
        ],
    }

    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=600.0) as client:
                resp = await client.post(OLLAMA_URL, json=payload)
                resp.raise_for_status()
                return resp.json()["message"]["content"]
        except (httpx.HTTPStatusError, httpx.ConnectError) as e:
            if attempt < max_retries:
                await asyncio.sleep(2)
                continue
            raise
