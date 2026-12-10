"""Errors the pipeline raises."""

from __future__ import annotations


class PipelineError(RuntimeError):
    """A primer cannot be built: no usable outline, verses missing, or a failed final check."""
