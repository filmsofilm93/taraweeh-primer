"""Add the word of the night to nights that were stored before the Quran had word data.

Run it from the project folder, with the virtual environment on:

    python scripts/add_word.py --nights 4-30 --dry-run
    python scripts/add_word.py --nights 1-30

Why it exists. Nights 4 to 30 were written on 10 and 11 Dec 2026 while the
Quran Foundation credentials were the pre-live pair, which reaches surahs 1
and 2 only. Their verses had no word data, so the word of the night was
skipped ("no word data for the candidate verses"), and their bundles carry no
Uthmani text, no audio link and no surah names. With the production pair the
stored Quran can be filled.

Building such a night again with scripts/generate.py --force would do more
than add the word. The lesson's and the occasions' requests carry the verse's
Arabic as the page shows it, which is now the Uthmani text, so the model would
be asked for them afresh; and the Urdu strings go to the model as one list,
so a list with one more line in it has every line translated again. Text that
was read, and the lines of data/hidden.txt that hide its faults, would be
replaced by text nobody has read.

So this script adds the one part that was missing and changes nothing else:

1. Fills the stored Quran for the night's range from the Quran Foundation API
   (Uthmani text, word data, audio links, surah details), as every build does.
2. Reads the night's outline from the model's saved replies and makes sure it
   is the outline the stored primer was built from. A night whose saved
   outline is missing or differs is left alone.
3. Runs the word stage exactly as a build does (app/pipeline/word.py: Prompt 6,
   one search in the pinned dictionary, Prompt 2), with the same prompts and
   the same checks. No other stage is run, and the model is refused any other
   stage.
4. Translates the word's one line, and its dictionary quote, into each other
   language with the translation stage's own requests (Prompts 3 and 7), for
   those two things alone.
5. Puts the word into the stored primers, runs the checks a build runs before
   it saves, and writes the bundles again. Every other part of the content is
   compared with what was stored and must be identical.

A night that already has its word is not asked about again: its stored Quran
is filled and its bundles are written again, so they carry what the API added.

A primer that cannot be finished (its word fails the last checks, or the
word's line cannot be translated) is not saved, and the model replies it
used are forgotten, as a failed build's are (app/pipeline/replies.py): the
next run asks for them afresh instead of being served the replies that
failed. A word that is not chosen, or a quote whose translation fails, is
left out quietly as a build leaves it out, and its replies are kept.

The word's dictionary quote stays hidden until Qasim approves its ID
(data/approved.txt); the review list is written again at the end.

--dry-run asks the model nothing, sends no search and no Quran API call, and
writes no bundle. It says, for each night, whether its outline is saved and
is the stored one, and whether the candidate verses have word data yet.

Cost: for a night, about three to six small model calls in English and two in
Urdu, and one Qaf search. Nothing here is written by hand: the word is read
from the stored verse, the quote is cut from the stored passage.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, generation, nights, quran_store, versions  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.models import EventLog, Passage, Primer  # noqa: E402
from app.pipeline import bundles, checks, outline, translate, word  # noqa: E402
from app.pipeline.build import approval_ids, find_current, load_range, quran_wording, run_label  # noqa: E402
from app.pipeline.costs import BUILT_EVENT  # noqa: E402
from app.pipeline.errors import PipelineError  # noqa: E402
from app.pipeline.quoting import PassageStore, Report, SearchBudget, quietly  # noqa: E402
from app.pipeline.replies import UsedReplies  # noqa: E402
from app.pipeline.spelling import plain_latin  # noqa: E402
from app.providers.llm import CACHE_NAMESPACE  # noqa: E402
from app.providers.types import LLMError, QafBudgetReached  # noqa: E402
from app.quran_meta import get_meta  # noqa: E402
from app.sources import get_sources  # noqa: E402

#: The stages this script may ask the model for: the word (Prompt 6), its
#: dictionary quote (Prompt 2) and, for another language, their translation.
ENGLISH_STAGES = frozenset({word.FEATURE, checks.DICTIONARY.stage})
TRANSLATION_STAGES = frozenset({translate.STAGE})

#: The note a build left when it skipped the word (app/pipeline/word.py).
SKIPPED_NOTE = "no word data for the candidate verses: word of the night skipped"
#: The parts of a stored primer this script may change.
MAY_CHANGE = ("word", "report")


class SavedReplies:
    """The model's saved replies and nothing else.

    A request that has no saved reply raises LLMError: nothing is asked and
    nothing is paid for.
    """

    def __init__(self, llm):
        self._llm = llm
        self.model = getattr(llm, "model", "")

    def call_json(self, *, stage, prompt, schema, system=None, max_tokens=4096, label=""):
        key = self._llm.cache_key(
            stage=stage, prompt=prompt, schema=schema, system=system, max_tokens=max_tokens
        )
        stored = self._llm.cache.get(CACHE_NAMESPACE, key)
        if not (isinstance(stored, dict) and "reply" in stored):
            raise LLMError(f"no saved reply for stage {stage!r}")
        return stored["reply"]


class OnlyStages:
    """The model, for the named stages only. Any other stage is refused, unasked."""

    def __init__(self, llm, stages):
        self._llm = llm
        self._stages = frozenset(stages)
        self.model = getattr(llm, "model", "")

    def call_json(self, *, stage, **request):
        if stage not in self._stages:
            raise LLMError(f"stage {stage!r} is not one this script may ask for")
        return self._llm.call_json(stage=stage, **request)


def saved_outline(llm, data, report: Report) -> dict:
    """The night's outline as a build gets it, from the saved replies. Raises PipelineError without one."""
    return outline.make_outline(
        SavedReplies(llm),
        from_key=data.from_key,
        to_key=data.to_key,
        translation_name=data.translation_name,
        lines=outline.verse_lines(data.keys, data.translations),
        label=run_label(data.from_key, data.to_key, versions.SOURCE_LANGUAGE),
        report=report,
        meta=get_meta(),
    )


def outline_differences(plan: dict, content: dict) -> list[str]:
    """How a saved outline differs from the one a stored primer was built from (empty: it is the same).

    A build stores the outline's lines in plain spelling (``plain_latin``),
    so the comparison is made in plain spelling too.
    """
    found: list[str] = []
    if plain_latin(plan["summary"]) != content.get("summary"):
        found.append("the summary")
    stored_themes = content.get("themes") or []
    if len(plan["themes"]) != len(stored_themes):
        found.append("the number of themes")
    else:
        for number, (theme, stored) in enumerate(zip(plan["themes"], stored_themes), start=1):
            same = (
                plain_latin(theme["title"]) == stored.get("title")
                and plain_latin(theme["gist"]) == stored.get("gist")
                and theme["from_key"] == stored.get("from_key")
                and theme["to_key"] == stored.get("to_key")
            )
            if not same:
                found.append(f"theme {number}")
    stored_listen = content.get("listen_for") or []
    if len(plan["listen_for"]) != len(stored_listen):
        found.append("the number of verses to listen for")
    else:
        for number, (item, stored) in enumerate(zip(plan["listen_for"], stored_listen), start=1):
            if item["verse_key"] != stored.get("verse_key") or plain_latin(item["why"]) != stored.get("why"):
                found.append(f"verse to listen for {number}")
    return found


def merged_report(stored: dict | None, new: Report, note: str, needs_approval: list[str]) -> dict:
    """A stored primer's report with what this run added. Nothing else in it changes."""
    out = copy.deepcopy(stored or {})
    fresh = new.as_dict()
    said = Report()
    said.note(word.FEATURE, note)
    kept = [n for n in out.get("notes") or [] if not (n.get("stage") == word.FEATURE and n.get("note") == SKIPPED_NOTE)]
    out["notes"] = kept + fresh["notes"] + said.notes
    for name in ("failed_checks", "dropped", "term_hits"):
        out[name] = list(out.get(name) or []) + fresh[name]
    searches = dict(out.get("searches") or {})
    for feature, count in fresh["searches"].items():
        searches[feature] = searches.get(feature, 0) + count
    out["searches"] = searches
    out["needs_approval"] = needs_approval
    return out


def unchanged_elsewhere(before: dict, after: dict) -> bool:
    """True when two contents differ in nothing but the parts this script may change."""
    strip = lambda content: {k: v for k, v in content.items() if k not in MAY_CHANGE}  # noqa: E731
    return strip(before) == strip(after)


def save_checked(session, row: Primer, content: dict, language: str, sources) -> list[str]:
    """Run a build's last checks on ``content`` and store it on ``row``. Returns the problems (empty: saved)."""
    if not unchanged_elsewhere(row.content, content):
        return ["a part other than the word and the report would change"]
    sentences, books = bundles.stored_passages(session, content)
    problems = checks.content_problems(content, sentences, language=language, meta=get_meta())
    problems += checks.book_problems(content, books, checks.pinned_books(sources))
    if problems:
        return problems
    row.content = content
    session.add(EventLog(
        kind=BUILT_EVENT, scope=language,
        data={"label": run_label(row.from_key, row.to_key, language), "by": "add_word"},
    ))
    return []


def add_english(session, row: Primer, data, plan: dict, *, qaf, llm, sources, when: str) -> tuple[bool, list[str]]:
    """The word stage for one stored English primer. ``(added, lines to print)``."""
    label = run_label(data.from_key, data.to_key, versions.SOURCE_LANGUAGE)
    report = Report()
    budget = SearchBudget(qaf, report, label=label)
    passages = PassageStore(session, budget, report)
    dictionary_book = sources.dictionary_author.book_id if sources.dictionary_author else ""
    blocklist = checks.load_blocklist(get_settings().data_dir / "word_blocklist.txt")
    used = UsedReplies(llm)  # forgotten if the primer with its word cannot be saved
    the_word = None
    with quietly(report, word.FEATURE, "word of the night"):
        the_word = word.find_word(
            budget, OnlyStages(used, ENGLISH_STAGES), themes=plan["themes"], listen_for=plan["listen_for"],
            verses=data.by_key, translations=data.translations, dictionary_book_id=dictionary_book,
            blocklist=blocklist, passages=passages, label=label, report=report,
        )
    said = [f"{entry['stage']}: {entry.get('note') or entry.get('reason')}" for entry in report.notes + report.dropped]
    if not the_word:
        return False, ["no word was chosen"] + said
    content = copy.deepcopy(row.content)
    content["word"] = {**the_word, "why": plain_latin(the_word["why"])}
    content["report"] = merged_report(
        content.get("report"), report,
        f"word of the night added on {when} by scripts/add_word.py, once the stored Quran had word data; "
        "every other part is as it was built",
        approval_ids(content),
    )
    passages.save()
    session.flush()
    problems = save_checked(session, row, content, versions.SOURCE_LANGUAGE, sources)
    if problems:
        used.forget()
        return False, ["the primer with its word failed the checks: " + "; ".join(problems[:5])] + said
    quote = "with a dictionary quote" if the_word.get("passage_id") else "without a dictionary quote"
    return True, [f"{the_word['verse_key']} word {the_word['position']}, {quote}"] + said


def add_translation(session, row: Primer, english: dict, language: str, *, llm, sources, when: str) -> tuple[bool, list[str]]:
    """The word of a finished English primer, put into one stored translation of it."""
    label = run_label(row.from_key, row.to_key, language)
    report = Report()
    used = UsedReplies(llm)  # forgotten if this translation cannot be saved
    only = OnlyStages(used, TRANSLATION_STAGES)
    new = copy.deepcopy(english["word"])
    meta = get_meta()
    try:
        # Arabic: the night's stored Quran text, which the line may not repeat.
        quran = quran_wording(session, row.from_key, row.to_key, meta) if language == "ar" else None
        texts = translate.translate_strings(
            only, [{"id": "word.why", "text": new["why"]}], language, label=label, report=report,
            quran=quran,
        )
    except PipelineError as exc:
        used.forget()
        return False, [f"its line could not be translated ({exc})"]
    new["why"] = texts["word.why"]
    if new.get("passage_id") and language in checks.QUOTES_AS_WRITTEN:
        new.pop("quote_translation", None)  # shown as the book writes it: Prompt 7 is not asked
    elif new.get("passage_id"):
        passage = session.get(Passage, new["passage_id"])
        translated = None
        if passage is None:
            report.drop(translate.STAGE, new["id"], "its passage is not stored")
        else:
            translated = translate.translate_quote(
                only, language=language, passage=passage, sentences=new["sentences"],
                english=new["quote_translation"], label=label, report=report, item=new["id"],
            )
        if translated is None:  # as translate._drop_quote does for a word: the word stays, without its quote
            for name in ("id", "passage_id", "sentences", "quote_translation"):
                new.pop(name, None)
        else:
            new["quote_translation"] = translated
    content = copy.deepcopy(row.content)
    content["word"] = new
    content["report"] = merged_report(
        content.get("report"), report,
        f"word of the night added on {when} by scripts/add_word.py from the English primer; "
        "every other part is as it was translated",
        approval_ids(content),
    )
    problems = save_checked(session, row, content, language, sources)
    said = [f"{entry['stage']}: {entry.get('note') or entry.get('reason')}" for entry in report.notes + report.dropped]
    if problems:
        used.forget()
        return False, ["the translated primer with its word failed the checks: " + "; ".join(problems[:5])] + said
    return True, said


def keep_build_time(primer: Primer) -> None:
    """Give a primer row the build time its shipped bundle carries.

    A database that was filled from the bundles made its rows today. The
    bundle written from such a row would say the night was built today, and
    it was not: only its word was added (the report says when).
    """
    path = bundles.PRIMERS_DIR / bundles.bundle_name(primer.from_key, primer.to_key, primer.language)
    try:
        shipped = json.loads(path.read_text(encoding="utf-8"))["primer"]
        if shipped.get("primer_key") == primer.primer_key and shipped.get("created_at"):
            primer.created_at = datetime.fromisoformat(shipped["created_at"])
    except (OSError, ValueError, KeyError, TypeError):
        pass


def main(argv: list[str] | None = None) -> int:
    from scripts.generate import parse_nights, write_review

    parser = argparse.ArgumentParser(description="Add the word of the night to stored nights that lack it.")
    parser.add_argument("--nights", default="all", help='which nights: "4-30", "8" or "all" (default: all)')
    parser.add_argument("--dry-run", action="store_true",
                        help="ask the model nothing, send no search and no Quran API call, write no bundle")
    args = parser.parse_args(argv)

    all_nights = nights.compute_nights("juz", {}, {})
    numbers = {(n.from_key, n.to_key): n.number for n in all_nights}
    try:
        chosen = [all_nights[n - 1] for n in parse_nights(args.nights, len(all_nights))]
    except ValueError as exc:
        parser.error(str(exc))

    db.init_engine()
    db.create_all()
    with db.session_scope() as session:
        quran_store.load_local(session)
    with db.session_scope() as session:
        shipped = generation.load_seeds(session)
    if shipped:
        print(f"Loaded {shipped} primer(s) shipped in data/primers/ into this database.")

    from app.providers import get_llm, get_qaf

    sources = get_sources()
    llm = get_llm()
    qaf = None if args.dry_run else get_qaf()
    others = [code for code in versions.LANGUAGES if code != versions.SOURCE_LANGUAGE]
    today = datetime.now(timezone.utc)
    when = f"{today.day} {today:%b %Y}"
    added: list[int] = []
    left: list[str] = []
    stopped = False

    for night in chosen:
        print(f"\nNight {night.number}: {night.from_key} to {night.to_key}", flush=True)
        with db.session_scope() as session:
            data = load_range(session, night.from_key, night.to_key, sources, fetch=not args.dry_run)
            english = find_current(session, night.from_key, night.to_key, versions.SOURCE_LANGUAGE, sources)
            if english is None or english.status != Primer.READY or not english.content:
                left.append(f"night {night.number}: no ready English primer is stored")
                print("  no ready English primer is stored: left alone")
                continue

            if english.content.get("word"):
                print("  has its word already")
            else:
                try:
                    plan = saved_outline(llm, data, Report())
                except PipelineError as exc:
                    left.append(f"night {night.number}: its outline is not among the saved replies ({exc})")
                    print(f"  its outline is not among the saved replies: left alone ({exc})")
                    continue
                differs = outline_differences(plan, english.content)
                if differs:
                    left.append(f"night {night.number}: the saved outline is not the stored one ({', '.join(differs)})")
                    print(f"  the saved outline is not the stored one ({', '.join(differs)}): left alone")
                    continue
                keys = [k for k in word.candidate_keys(plan["listen_for"], plan["themes"])
                        if k in data.by_key and word.real_words(data.by_key[k])]
                print(f"  outline: saved, and the stored one. Candidate verses with word data: {len(keys)}")
                if args.dry_run:
                    continue
                try:
                    done, lines = add_english(
                        session, english, data, plan, qaf=qaf, llm=llm, sources=sources, when=when,
                    )
                except QafBudgetReached as exc:
                    print(f"\nSTOPPED: {generation.safe_error(exc)}\nTell Qasim. Nothing more was added.")
                    stopped = True
                    break
                for line in lines:
                    print(f"  en: {line}")
                if not done:
                    session.rollback()
                    left.append(f"night {night.number}: {lines[0]}")
                    continue
                session.commit()
                added.append(night.number)

            if args.dry_run:
                continue
            # Each other language: the word, where its English primer has one and it has none.
            for language in others:
                row = find_current(session, night.from_key, night.to_key, language, sources)
                if row is None or row.status != Primer.READY or not row.content:
                    continue
                if row.content.get("word") or not english.content.get("word"):
                    continue
                done, lines = add_translation(
                    session, row, english.content, language, llm=llm, sources=sources, when=when,
                )
                for line in lines:
                    print(f"  {language}: {line}")
                if done:
                    session.commit()
                    print(f"  {language}: word added")
                else:
                    session.rollback()
                    left.append(f"night {night.number} ({language}): {lines[0]}")

            # The bundles again, with what the Quran API added for the verses the pages show.
            for language in versions.LANGUAGES:
                row = find_current(session, night.from_key, night.to_key, language, sources)
                if row is not None and row.status == Primer.READY and row.content:
                    keep_build_time(row)
                    path = bundles.write_bundle(session, row)
                    print(f"  wrote {path.relative_to(ROOT)}")

    if not args.dry_run:
        write_review(numbers)
    print("\n=== Done ===")
    print(f"Word of the night added to {len(added)} night(s): {', '.join(str(n) for n in added) or 'none'}.")
    if left:
        print("Left as they were:")
        for line in left:
            print(f"  - {line}")
    if not args.dry_run:
        print("Next: read the new lines (python scripts/check_bundles.py --parts), then run "
              "scripts/check_bundles.py and scripts/check_quotes.py.")
    return 1 if left or stopped else 0


if __name__ == "__main__":
    raise SystemExit(main())
