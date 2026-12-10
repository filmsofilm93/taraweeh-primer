"""The model: Anthropic's API, asked for JSON only.

The brief: "Anthropic API, model name from LLM_MODEL, low temperature,
JSON-only replies", "ask for structured output, through tool use or a JSON
schema, not free text", "cache every model reply on a hash of the stage
version, the model name and the input", and "log input and output tokens for
every call so cost_report.py can price a night".

How that is done here (Anthropic's guidance for claude-sonnet-5-5, read
10 Dec 2026):

- Structured output goes through ``output_config.format`` with a JSON schema.
  Forcing a tool call, the older way, is refused by this model.
- The current API refuses ``temperature`` on every model, so there is no
  "low temperature" to set. ``output_config.effort`` is the dial that is
  left; it is set a step below the API's default (see ``DEFAULT_EFFORT``).
- The API's grammar does not enforce every JSON Schema rule (lengths, item
  counts), so each reply is checked again here with ``jsonschema`` against
  the caller's own schema. An invalid reply is asked for once more, then the
  call fails with ``LLMError``.
- A reply that passed the check is cached on disk beside the HTTP cache, so
  a rerun with nothing changed costs nothing.
- That check is only the JSON schema. The pipeline's own checks run later,
  so a cached reply can still be one a primer fails on. The pipeline
  therefore writes down the cache key of every reply a build uses
  (``cache_key``) and, when the build fails, has them forgotten
  (``forget``): the next attempt asks the model again instead of being
  served the replies that failed.
- Every real call writes an ``event_log`` row with its token counts.

The model never supplies Quran text, hadith or tafsir: the prompts ask for
verse keys and sentence numbers, and code copies every quotation.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import anthropic
import jsonschema

from .. import versions
from .http import DiskCache, tests_running
from .types import LLMError

log = logging.getLogger(__name__)

#: Passed explicitly so the app never depends on an ANTHROPIC_BASE_URL that
#: happens to be in the environment.
API_BASE_URL = "https://api.anthropic.com"

#: How hard the model thinks: "low", "medium", "high", "xhigh" or "max". The
#: API's own default for claude-sonnet-5-5 is "high". "medium" is the balance
#: chosen here between care with religious text and cost; it has not been
#: measured yet (scripts/cost_report.py is how to check).
DEFAULT_EFFORT = "medium"

#: Stages that are asked with another effort than the client's own. The quiz's
#: writer (Prompt 9) is asked with "low": on 10 Dec 2026, with its rules
#: tightened, it thought for more than 10,000 tokens at "medium" and then for
#: more than 16,000, was cut off both times and gave no quiz, for 31 cents.
#: It proposes questions; the judging is done by code and by the second pass
#: (Prompt 10), which stays at the client's effort. A stage that is not named
#: here is asked, and cached, exactly as before.
STAGE_EFFORT: dict[str, str] = {"quiz": "low"}

#: The model's thinking is billed inside ``max_tokens``. A caller's
#: ``max_tokens`` means "room for the reply", so this much is added for
#: thinking. Only tokens actually used are billed.
THINKING_ALLOWANCE = 4000

#: Stages whose thinking needs more room than that. The quiz's writer weighs
#: every question against a long list of rules: on 10 Dec 2026, at "low", it
#: used between 7,500 and 10,000 output tokens for a reply of about 2,000,
#: and one reply was cut off at the old limit and had to be paid for twice.
#: The room is not part of a reply's cache key, and only tokens used are billed.
STAGE_THINKING_ALLOWANCE: dict[str, int] = {"quiz": 10000}

#: Anthropic's opt-in retry on a substitute model when a request is declined
#: for policy reasons. "default" is safe on every model: where a model has no
#: fallback the request simply runs on that model alone.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

CACHE_NAMESPACE = "llm"
EVENT_KIND = "llm_call"

_JSON_ONLY = (
    "Reply with one JSON value only: no prose before or after it and no code fences. "
    "It must match this JSON Schema:\n"
)
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _api_schema(schema: dict) -> tuple[dict, bool]:
    """The schema as the API's grammar accepts it, and whether it was wrapped.

    The API wants an object at the top, so a list schema (Prompts 3 and 4
    return lists) is wrapped as ``{"result": [...]}`` and unwrapped again.
    Rules the grammar cannot enforce move into the description text; the
    caller's schema is still enforced afterwards by ``jsonschema``.
    """
    wrapped = schema.get("type") != "object"
    target = (
        {
            "type": "object",
            "properties": {"result": schema},
            "required": ["result"],
            "additionalProperties": False,
        }
        if wrapped
        else schema
    )
    return anthropic.transform_schema(target), wrapped


def _first_problem(validator: Any, reply: Any) -> str:
    """The first way a reply breaks the schema, in one line, or ''."""
    error = jsonschema.exceptions.best_match(validator.iter_errors(reply))
    if error is None:
        return ""
    where = "/".join(str(part) for part in error.absolute_path)
    return f"{error.message[:300]}" + (f" (at {where})" if where else "")


class AnthropicLLM:
    """Calls the Anthropic Messages API and returns checked JSON."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        cache: DiskCache | None = None,
        client: Any = None,
        effort: str | None = DEFAULT_EFFORT,
        log_event: Callable[[str, str, dict], bool] | None = None,
    ):
        self.model = model
        self.effort = effort
        self.cache = cache or DiskCache(None)
        self._api_key = api_key
        # api_key and base_url are passed explicitly: with an explicit key the
        # SDK reads no credential from the environment.
        # The SDK itself retries network errors, 429s and 5xx answers twice.
        self._real = client is None  # no stand-in: calls would reach Anthropic and cost money
        self._client = client or anthropic.Anthropic(api_key=api_key, base_url=API_BASE_URL, max_retries=2)
        self._log_event = log_event
        self._use_fallbacks = True
        self._plain_schemas: set[str] = set()  # schemas the API's grammar refused

    def __repr__(self) -> str:  # never show the key
        return f"<AnthropicLLM {self.model}>"

    # -- the one public call ------------------------------------------------

    def call_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict,
        system: str | None = None,
        max_tokens: int = 4096,
        label: str = "",
    ) -> dict | list:
        """Ask for a JSON reply that matches ``schema`` and return it parsed.

        ``stage`` is a key of versions.STAGE_VERSIONS. ``max_tokens`` is the
        room for the reply itself. Raises LLMError when the call fails or
        when two replies in a row do not match the schema.
        """
        try:
            validator_class = jsonschema.validators.validator_for(schema)
            validator_class.check_schema(schema)
        except jsonschema.SchemaError as exc:
            raise LLMError(f"The schema for stage {stage!r} is not valid JSON Schema: {exc.message}") from None
        validator = validator_class(schema)

        stage_version = versions.STAGE_VERSIONS.get(stage, 0)
        key = self.cache_key(stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens)
        stored = self.cache.get(CACHE_NAMESPACE, key)
        if isinstance(stored, dict) and "reply" in stored and not _first_problem(validator, stored["reply"]):
            return stored["reply"]

        problem = ""
        room = max_tokens
        for attempt in (1, 2):
            ask = prompt
            if problem:
                ask = (
                    f"{prompt}\n\n(An earlier reply to this request was rejected: {problem} "
                    "Reply again with JSON that fixes this.)"
                )
            response = self._ask(
                ask, schema, system, room, self.effort_for(stage),
                STAGE_THINKING_ALLOWANCE.get(stage, THINKING_ALLOWANCE),
            )
            usage = self._record(stage, label, response)
            reply, problem, cut_off = self._read(response, schema, validator)
            if not problem:
                self.cache.put(
                    CACHE_NAMESPACE,
                    key,
                    {
                        "stage": stage,
                        "stage_version": stage_version,
                        "model": self.model,
                        "label": label,
                        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "usage": usage,
                        "reply": reply,
                    },
                )
                return reply
            log.info("stage %s reply %d rejected: %s", stage, attempt, problem[:200])
            if cut_off:
                room *= 2
        raise LLMError(f"The model's reply for stage {stage!r} did not match the schema twice: {problem}")

    # -- the reply cache ------------------------------------------------------

    def cache_key(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict,
        system: str | None = None,
        max_tokens: int = 4096,
    ) -> str:
        """The name a reply to exactly this ``call_json`` request is cached under.

        A hash of the stage, its version, the model, the effort and the
        input (the brief: "a hash of the stage version, the model name and
        the input"). The label is not part of it. Nothing else may be added:
        a changed name would orphan every reply already saved.
        """
        stage_version = versions.STAGE_VERSIONS.get(stage, 0)
        return DiskCache.key(
            "llm", stage, stage_version, self.model, self.effort_for(stage), system or "", prompt, schema,
            max_tokens,
        )

    def effort_for(self, stage: str) -> str | None:
        """The effort a stage is asked with: its own (``STAGE_EFFORT``) or the client's.

        A client made with no effort at all (``effort=None``) sends none for
        any stage.
        """
        return STAGE_EFFORT.get(stage, self.effort) if self.effort else self.effort

    def forget(self, keys: Iterable[str]) -> int:
        """Delete cached replies by their ``cache_key``; the next such call asks the model again.

        Never raises. Returns how many of the keys are certainly gone from
        disk (a reply that could not be deleted is still never served again
        by this process).
        """
        return sum(1 for key in set(keys) if self.cache.delete(CACHE_NAMESPACE, key))

    # -- one request ----------------------------------------------------------

    def _ask(
        self,
        prompt: str,
        schema: dict,
        system: str | None,
        room: int,
        effort: str | None = None,
        thinking: int = THINKING_ALLOWANCE,
    ) -> Any:
        schema_key = DiskCache.key(schema)
        structured = schema_key not in self._plain_schemas
        api_schema: dict | None = None
        if structured:
            try:
                api_schema, _ = _api_schema(schema)
            except Exception:  # noqa: BLE001 - a schema shape the SDK cannot translate
                structured = False
                self._plain_schemas.add(schema_key)

        output_config: dict[str, Any] = {}
        if effort:
            output_config["effort"] = effort
        if structured:
            output_config["format"] = {"type": "json_schema", "schema": api_schema}
        else:
            # Fall back to a plain instruction; jsonschema still checks the reply.
            instruction = _JSON_ONLY + json.dumps(schema, ensure_ascii=False)
            system = f"{system}\n\n{instruction}" if system else instruction

        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": room + thinking,
            "messages": [{"role": "user", "content": prompt}],
        }
        if output_config:
            kwargs["output_config"] = output_config
        if system:
            kwargs["system"] = system

        try:
            return self._create(kwargs)
        except anthropic.BadRequestError as exc:
            message = self._scrub(str(getattr(exc, "message", exc)))
            if structured and re.search(r"schema|output_config|format|grammar", message, re.IGNORECASE):
                log.warning("the API refused a schema; asking again without the grammar")
                self._plain_schemas.add(schema_key)
                return self._ask(prompt, schema, system, room, effort, thinking)
            raise LLMError(f"The model API refused the request: {message[:400]}") from None
        except anthropic.AuthenticationError:
            raise LLMError("Anthropic did not accept the API key. Check the ANTHROPIC_API_KEY setting.") from None
        except anthropic.PermissionDeniedError:
            raise LLMError("This Anthropic key is not allowed to use the model.") from None
        except anthropic.NotFoundError:
            raise LLMError(f"Anthropic has no model named {self.model!r}. Check the LLM_MODEL setting.") from None
        except anthropic.RateLimitError:
            raise LLMError("Anthropic's rate limit was reached, even after retries.") from None
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic answered with an error ({exc.status_code}).") from None
        except anthropic.APIConnectionError:
            raise LLMError("Anthropic could not be reached.") from None

    def _create(self, kwargs: dict[str, Any]) -> Any:
        """Send one request. Streamed, so a long reply cannot hit an HTTP timeout."""
        if self._real and tests_running():
            raise LLMError("The model is never called while tests run: pass a stand-in client.")
        if self._use_fallbacks:
            try:
                with self._client.beta.messages.stream(
                    betas=[FALLBACK_BETA], fallbacks="default", **kwargs
                ) as stream:
                    return stream.get_final_message()
            except anthropic.BadRequestError as exc:
                if not re.search(r"fallback|beta", str(getattr(exc, "message", exc)), re.IGNORECASE):
                    raise
                log.warning("server-side fallback is not available here; carrying on without it")
                self._use_fallbacks = False
        with self._client.messages.stream(**kwargs) as stream:
            return stream.get_final_message()

    def _scrub(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    # -- reading a reply ------------------------------------------------------

    def _read(self, response: Any, schema: dict, validator: Any) -> tuple[Any, str, bool]:
        """(parsed reply, problem or '', whether the reply was cut off)."""
        stop = getattr(response, "stop_reason", None)
        if stop == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) or "no category given"
            raise LLMError(f"The model declined this request ({category}).")
        # A reply can open with a thinking block: read text blocks by type.
        text = "".join(
            block.text for block in (response.content or []) if getattr(block, "type", "") == "text"
        ).strip()
        if stop == "max_tokens":
            return None, "it was cut off before the end.", True
        fenced = _FENCE.match(text)
        if fenced:
            text = fenced.group(1)
        try:
            reply = json.loads(text)
        except ValueError:
            return None, "it was not valid JSON.", False
        if schema.get("type") != "object" and DiskCache.key(schema) not in self._plain_schemas:
            if not (isinstance(reply, dict) and "result" in reply):
                return None, 'it did not have the "result" field.', False
            reply = reply["result"]
        return reply, _first_problem(validator, reply), False

    def _record(self, stage: str, label: str, response: Any) -> dict:
        """Write the event row for one real call and return its token counts."""
        usage = getattr(response, "usage", None)
        counts = {
            name: int(getattr(usage, name, 0) or 0)
            for name in (
                "input_tokens",
                "output_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
        }
        data = {"label": label, "model": getattr(response, "model", None) or self.model, **counts}
        if self._log_event is not None:
            self._log_event(EVENT_KIND, stage, data)
        else:
            from . import log_event

            log_event(EVENT_KIND, stage, data)
        return counts
