"""Shared Ollama communication for AirSense assistants."""

import os

import requests
from flask import current_app


class OllamaUnavailable(RuntimeError):
    pass


def chat(system_prompt: str, user_prompt: str, options: dict | None = None) -> str:
    api_key = os.getenv("OLLAMA_API_KEY")
    body = {
        "model": os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if options:
        body["options"] = options
    try:
        response = requests.post(
            f"{os.getenv('OLLAMA_URL', 'http://localhost:11434')}/api/chat",
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            json=body,
            timeout=120,
        )
        response.raise_for_status()
        answer = response.json()["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("empty answer")
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        current_app.logger.warning("Ollama request failed: %s", error)
        raise OllamaUnavailable from error
    return answer.strip()
