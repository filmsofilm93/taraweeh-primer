"""The model replies one build used, so that a failed build can have them forgotten.

The model client caches every reply that matches its JSON schema, and the
pipeline's own checks run after that. So a reply can be saved and then fail
a check, and a primer can fail because of it. If the reply stayed saved, the
next attempt (the lead's "Try again", the worker taking the primer again, or
scripts/generate.py run again) would send the same prompts, be served the
same replies, and fail the same way every time.

So each build asks the model through ``UsedReplies``, which writes down the
cache key of every reply the build reads or stores. When the build fails,
``build.build_language`` calls ``forget`` and those replies are deleted: the
next attempt asks the model again. When the build succeeds nothing is
deleted, so a night that is ready stays fully cached and costs nothing to
build again.

What is never touched here: answers from Qaf. A search result is a fact, not
something a check can fail, and searches count against the weekly stop, so
they stay cached whatever happens to the primer.

A model stand-in with no cache (the tests' fakes) has nothing to forget and
is passed through unchanged.
"""

from __future__ import annotations

import logging

from ..providers.types import LLM

log = logging.getLogger(__name__)


class UsedReplies:
    """The model as one build sees it, with a note of every cached reply the build uses.

    It satisfies the ``LLM`` protocol and hands every call straight on. The
    wrapped client may offer ``cache_key(...)`` and ``forget(keys)``, as
    ``AnthropicLLM`` does; without them there is nothing to note.
    """

    def __init__(self, llm: LLM):
        self._llm = llm
        self.keys: list[str] = []

    @property
    def model(self) -> str:
        return getattr(self._llm, "model", "")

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
        """Ask the model, noting first where its reply is (or will be) cached."""
        key_of = getattr(self._llm, "cache_key", None)
        if key_of is not None:
            # Noted before the call: whether the reply is then read from the
            # cache or stored in it, this build has used it.
            self.keys.append(
                key_of(stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens)
            )
        return self._llm.call_json(
            stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens, label=label
        )

    def forget(self) -> int:
        """Have every reply this build used deleted from the cache. Returns how many were noted.

        Never raises, because it runs while a build's own error is on its way
        up and must not replace it. (A cache that cannot delete stops serving
        those replies instead: see ``DiskCache.delete``.)
        """
        forget = getattr(self._llm, "forget", None)
        noted = len(set(self.keys))
        if forget is None or not noted:
            return 0
        try:
            forget(self.keys)
        except Exception as exc:  # noqa: BLE001 - the build's own error matters more
            log.warning("saved model replies could not be forgotten (%s)", type(exc).__name__)
            return 0
        self.keys = []
        return noted
