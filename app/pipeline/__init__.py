"""The pipeline that builds a night's primer.

One rule holds it together: the model never supplies Quran text, hadith or
tafsir. It selects, summarises and translates. It returns verse keys and
sentence numbers, and code copies every quotation from the stored source.

- ``prompts.py``    the seven prompts and the JSON each returns
- ``checks.py``     every code check a primer passes before it is saved
- ``quoting.py``    Prompt 2, the search budget, the passages a build reads
- ``outline.py``    Prompt 1: summary, themes, listen-for verses
- ``lesson.py``     the lesson quote from the pinned tafsir books
- ``deeper.py``     Prompt 4 and up to two quotes per theme
- ``word.py``       Prompt 6 and the dictionary entry
- ``occasions.py``  why it was revealed
- ``duas.py``       Prompt 5: the supplications in the range
- ``translate.py``  Prompts 3 and 7: the primer in another language
- ``build.py``      the eight steps, in order, and saving
- ``replies.py``    the cached model replies a build used, forgotten if it fails
- ``bundles.py``    pre-generated primers as files in data/primers/
- ``costs.py``      the model's prices, for cost_report.py and generate.py
"""

from .build import build_language, build_range, find_current, save_primer
from .errors import PipelineError
from .keys import current_primer_key, pinned_author_set

__all__ = [
    "PipelineError",
    "build_language",
    "build_range",
    "current_primer_key",
    "find_current",
    "pinned_author_set",
    "save_primer",
]
