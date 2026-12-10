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

Optional parts keep their own note
----------------------------------
The in-depth summary and the quiz are optional: when one of them cannot be
made, the primer is saved without it and the night is still ready. "This
build failed" therefore means two different things, and each has its own
note of replies:

- The primer failed (no usable outline, a failed last check, a translation
  that cannot be kept). The build's note is forgotten, as above. The replies
  of an optional part are not in that note: they did not cause the failure,
  and the quiz of a range is the same whatever happens to its outline.
- One optional part failed (its replies did not pass their checks, or the
  second pass refused too many questions). Only that part's own note is
  forgotten (``own_replies``), so a later build of the range asks for that
  part afresh, and every stage that succeeded keeps what was paid for.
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

    def apart(self) -> "UsedReplies":
        """A fresh note on the same model, for one optional part of the primer.

        What is asked through it is noted there and not here, so this
        build's ``forget`` leaves those replies alone and the part's own
        ``forget`` touches nothing else.
        """
        return UsedReplies(self._llm)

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


def own_replies(llm: LLM) -> UsedReplies:
    """The model as one optional part sees it: a note of that part's replies and no others."""
    apart = getattr(llm, "apart", None)
    return apart() if callable(apart) else UsedReplies(llm)
