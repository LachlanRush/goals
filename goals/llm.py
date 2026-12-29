"""The local model: llama-server's OpenAI-compatible API on this PC (llama-server.service, DESIGN.md "Models")."""
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

URL = os.environ.get("GOALS_LLM_URL", "http://127.0.0.1:8080")
# In its container the model is reached through idle-code, which is gone for a few seconds when it restarts: keep trying
# this long (seconds) when nothing's listening there.
WAIT = float(os.environ.get("GOALS_LLM_WAIT", "0"))

# Qwen's recommended sampling (Unsloth's Qwen4 page): thinking and non-thinking differ.
THINKING = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0}
LIVE = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5}


class Unavailable(Exception):
    """The model isn't answering (the service is stopped or still loading)."""


def _post(body: dict, timeout: int):
    req = urllib.request.Request(f"{URL}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    until = time.monotonic() + WAIT
    while True:
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except OSError as e:
            refused = isinstance(getattr(e, "reason", None), ConnectionRefusedError)
            if not refused or time.monotonic() >= until:
                raise Unavailable(f"The local model isn't answering ({e})") from e
        time.sleep(1)


def stream(messages: list[dict], max_tokens: int = 1200) -> Iterator[str]:
    """A live reply, piece by piece. Thinking off, so the first words come straight away. Unavailable if it stops partway:
    a server that dies just ends the reply, and only the finish reason tells that from the real end."""
    body = {"messages": messages, "max_tokens": max_tokens, "stream": True,
            "chat_template_kwargs": {"enable_thinking": False}, **LIVE}
    finished = False
    with _post(body, timeout=300) as r:
        try:
            for line in r:
                line = line.decode().strip()
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                for ch in json.loads(line[6:]).get("choices", []):
                    piece = ch.get("delta", {}).get("content")
                    if piece:
                        yield piece
                    finished = finished or bool(ch.get("finish_reason"))
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as e:
            raise Unavailable(f"The local model stopped partway ({e})") from e
    if not finished:
        raise Unavailable("The local model stopped partway")


def prefill(messages: list[dict]) -> None:
    """Read a prompt in without answering, so the real request that follows finds it cached."""
    body = {"messages": messages, "max_tokens": 1, "chat_template_kwargs": {"enable_thinking": False}, **LIVE}
    with _post(body, timeout=600) as r:
        r.read()


def answer(messages: list[dict], max_tokens: int = 400, **sampling) -> str:
    """A short plain reply, all at once, thinking off."""
    body = {"messages": messages, "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False},
            **LIVE, **sampling}
    with _post(body, timeout=300) as r:
        return (json.load(r)["choices"][0]["message"].get("content") or "").strip()


def json_answer(messages: list[dict], schema: dict, think: bool = True, max_tokens: int = 6000, **sampling) -> dict:
    """A reply shaped by a JSON schema. Thinking on by default: used where quality matters more than speed.

    llama-server only holds the reply to the schema's shape; the model never sees its descriptions. So they go in the
    prompt too, at the end, where they don't disturb what's cached.
    """
    last = messages[-1]
    messages = [*messages[:-1], last | {"content": f"{last['content']}\n\n---\nReply with JSON following this schema and "
                                                   f"its descriptions:\n{json.dumps(schema, ensure_ascii=False)}"}]
    body = {"messages": messages, "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": think}, **(THINKING if think else LIVE), **sampling,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}}
    with _post(body, timeout=900) as r:
        d = json.load(r)
    text = d["choices"][0]["message"].get("content") or ""
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise Unavailable(f"The local model's answer wasn't valid JSON: {text[:200]!r}") from e
