"""Test helpers for the outside-service clients: fake HTTP, fake model, saved answers.

No test touches the network. The JSON under tests/fixtures/ is real: answers
the Quran Foundation API and Qaf gave, saved to files.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import requests

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name: str) -> Any:
    """A saved real API answer, such as ``fixture("qaf/passage_radius2.json")``."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Fake HTTP (stands in for requests.Session)


class FakeResponse:
    def __init__(self, status: int = 200, body: Any = None, headers: dict | None = None):
        self.status_code = status
        self._body = body
        self.headers = requests.structures.CaseInsensitiveDict(headers or {})
        self.content = b"" if body is None else json.dumps(body).encode("utf-8")

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


class FakeSession:
    """Answers requests from a list (in order) or from a function, and records each one."""

    def __init__(self, answers: list | Callable[..., Any] | None = None):
        self.answers = answers if answers is not None else []
        self.calls: list[dict] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        call = {"method": method, "url": url, **kwargs}
        self.calls.append(call)
        if callable(self.answers):
            answer = self.answers(call)
        else:
            if not self.answers:
                raise AssertionError(f"unexpected request: {method} {url}")
            answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, FakeResponse):
            return answer
        return FakeResponse(200, answer)


class Sleeps:
    """Stands in for time.sleep and remembers how long each wait was."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


# --------------------------------------------------------------------------
# Fake model client (stands in for anthropic.Anthropic)


def model_message(
    text: str,
    *,
    stop_reason: str = "end_turn",
    input_tokens: int = 100,
    output_tokens: int = 20,
    model: str = "claude-sonnet-5-5",
    category: str | None = None,
) -> SimpleNamespace:
    """A reply shaped like the SDK's Message, opening with an empty thinking block."""
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category=category) if stop_reason == "refusal" else None,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=None,
            cache_creation_input_tokens=0,
        ),
        model=model,
    )


class _Stream:
    def __init__(self, message: Any):
        self._message = message

    def __enter__(self) -> "_Stream":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def get_final_message(self) -> Any:
        return self._message


class FakeAnthropic:
    """Hands out prepared replies (texts, messages or exceptions) and records each request."""

    def __init__(self, replies: list):
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(stream=self._plain)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._beta))

    def _next(self, kwargs: dict, beta: bool) -> _Stream:
        self.calls.append({"beta": beta, **kwargs})
        if not self.replies:
            raise AssertionError("unexpected model call")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Stream(model_message(reply) if isinstance(reply, str) else reply)

    def _plain(self, **kwargs: Any) -> _Stream:
        return self._next(kwargs, beta=False)

    def _beta(self, **kwargs: Any) -> _Stream:
        return self._next(kwargs, beta=True)
