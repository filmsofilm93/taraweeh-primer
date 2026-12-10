"""Outside services, each behind one module so it can be swapped.

- quran.py: Quran Foundation API (and the open-dataset fallback)
- qaf.py:   Qaf, the classical-books library
- llm.py:   Anthropic, the model

The shapes they exchange with the rest of the app are in types.py.
"""
