"""What code itself can tell about the wording of the in-depth summary and the quiz.

Both parts are the model's own English. Prompts 8, 9 and 10 carry the rules,
and Prompt 10 has a second request judge every question; but a request to a
model is not a check, and its judgement differs from one run to the next. So
whatever a few lines of code can decide is decided here, the same way every
time, before or beside the model's judgement:

- ``names_not_in`` : a name written with a capital letter that the
  translation of the night's range never writes that way. The summary and
  the quiz may call a verse, a people or a religion only what the
  translation calls it (seen on 10 Dec 2026: a summary named a verse by a
  title that the translation does not use).
- ``sentence_case`` : a heading is written in sentence case. A word after
  the first keeps its capital only when the translation writes it with one
  (seen: two nights of eight came back in Title Case).
- ``speaks_to_reader`` : the summary tells what the passage says; it never
  turns to the reader ("you should", "we must").
- ``religion_glossed`` : the summary writes an explanation ("submission to
  Allah") where its verses write the religion's own name.
- ``lays_on_revered`` : a wrong answer that, beside its question, would put
  a word of harm or fault next to Allah, a prophet, an angel, Mary, the
  believers or a revealed Book (seen: a question on 5:75 whose wrong
  answers gave the Messiah and his mother a thunderbolt and years of
  wandering; the second pass did not catch it in three wordings).
- ``names_as_wrong`` : a wrong answer that is Allah or the Prophet. To mark
  either "wrong" is to deny them something (seen: the Prophet's name
  offered as a wrong answer to who was taken as an intimate friend).
- ``ruling_words`` : a question that uses the vocabulary of a ruling.
- ``other_faith_named`` : a question or an answer that names another
  faith's people, the hypocrites or the disbelievers.
- ``translator_words`` : a question or a right answer that uses a word its
  verses hold only inside the translator's brackets.

These are word lists, and a word list is blunt: it refuses some questions
that a careful reader would have passed. That is the side to err on. A
refused question costs a spare one; an unsound question shown costs trust.
None of these lists adds a word to anything a reader sees: code here only
refuses, or lowers a capital letter in a heading.

All of this reads English, the language both parts are written in. The Urdu
of a part is a translation of text that has already passed here.
"""

from __future__ import annotations

import re

from .spelling import plain_latin

# -- names the translation uses ---------------------------------------------------

_WORD = re.compile(r"[A-Za-z][A-Za-z']*")
#: Marks that may stand between the end of one sentence and the first word of the next.
_MARKS = "\"'“”‘’([{<*_"
_SENTENCE_END = ".!?:"


def _bare(word: str) -> str:
    """A word without the apostrophes around it and without a possessive ending."""
    word = word.strip("'")
    return word[:-2] if word.endswith("'s") else word


def _opens(text: str, start: int) -> bool:
    """Whether the word at ``start`` opens a sentence, or stands where one may open.

    It does when nothing but spaces, quotation marks and opening brackets
    separates it from the start of the text or from a full stop, a question
    or exclamation mark or a colon; and also when a quotation mark or a
    bracket stands right before it (a translator's addition often starts
    with a capital). A capital on such a word says nothing about whether it
    is a name.
    """
    before = text[:start].rstrip(" \t\n")
    stripped = before.rstrip(_MARKS)
    return not stripped or stripped[-1] in _SENTENCE_END or stripped != before


def _plain(text: str) -> str:
    """Plain spelling, and one kind of apostrophe, so that a name reads the same wherever it is written."""
    return plain_latin(text or "").replace("\u2019", "'").replace("\u2018", "'")


def _name_key(word: str) -> str:
    """A name as it is compared: its letters only, so "Qur'an" and "Quran" are one name."""
    return word.replace("'", "")


def _written(text: str) -> list[tuple[str, bool]]:
    """Every word of ``text``, in plain spelling, with whether it opens a sentence."""
    text = _plain(text)
    return [
        (_bare(match.group(0)), _opens(text, match.start()))
        for match in _WORD.finditer(text)
        if _bare(match.group(0))
    ]


class Names:
    """The words a translation writes with a capital letter because they are names.

    Built once from the translation of a night's range (the ``key|text``
    lines the prompts read, or the plain texts). A word is taken for a name
    when the translation writes it with a capital in the middle of a
    sentence, or when it writes it with a capital everywhere it appears.
    """

    def __init__(self, translation: str):
        middle: set[str] = set()
        capital: set[str] = set()
        lower: set[str] = set()
        for line in (translation or "").splitlines():
            # A line of a prompt is "key|text": the key is not part of the translation.
            text = line.partition("|")[2] if re.match(r"^\d{1,3}:\d{1,3}\|", line) else line
            for word, opens in _written(text):
                if word[0].isupper():
                    capital.add(word)
                    if not opens:
                        middle.add(word)
                else:
                    lower.add(word)
        found = middle | {word for word in capital if word.lower() not in lower}
        self.names = frozenset(_name_key(word) for word in found) | ALWAYS_NAMES

    def __contains__(self, word: str) -> bool:
        return _name_key(word) in self.names


#: Capitals that are not names: the pronoun, and words English always writes so.
_ALWAYS_CAPITAL = frozenset({"I"})
#: Names every English primer may use whatever the range: the interface itself
#: uses them. ("Islam" and "Muslims" are not here on purpose: a summary may
#: use them only where the translation of its range does.)
ALWAYS_NAMES = frozenset({"Allah", "Quran", "Prophet", "Messenger", "Muhammad"})


def names_not_in(text: str, names: Names) -> list[str]:
    """The words ``text`` writes as names that the translation never writes as one, in order.

    Only a capital in the middle of a sentence is read as the mark of a
    name: the first word of a sentence has one whatever it is.
    """
    missing: list[str] = []
    for word, opens in _written(text):
        if opens or not word[0].isupper() or word in _ALWAYS_CAPITAL:
            continue
        if word not in names and word not in missing:
            missing.append(word)
    return missing


def in_title_case(headings: list[str], names: Names) -> bool:
    """Whether a summary's headings are written in Title Case, taken together.

    Looked at: every word after a heading's first that has four letters or
    more and is not a name of the translation. The headings are in Title
    Case when more of those words have a capital than do not. One heading
    alone cannot say (a heading may be all names); the set of them can.
    """
    capital = lower = 0
    for heading in headings:
        for number, match in enumerate(_WORD.finditer(_plain(heading))):
            bare = _bare(match.group(0))
            if number == 0 or len(bare) < 4 or bare in names:
                continue
            if bare[0].isupper():
                capital += 1
            else:
                lower += 1
    return capital > lower


def sentence_case(heading: str, names: Names) -> str:
    """A heading in sentence case: the first word and names keep their capitals, no other word does.

    A word after the first keeps its capital when the translation writes it
    as a name (``Names``), and so does a word written all in capitals. Any
    other loses it. Nothing else in the heading changes (it is returned in
    plain spelling, as every model-written line is stored).
    """
    heading = _plain(heading)
    pieces: list[str] = []
    last = 0
    for number, match in enumerate(_WORD.finditer(heading)):
        word, bare = match.group(0), _bare(match.group(0))
        keep = number == 0 or not word[0].isupper() or bare in names or (len(bare) > 1 and bare.isupper())
        pieces += [heading[last:match.start()], word if keep else word[0].lower() + word[1:]]
        last = match.end()
    return "".join(pieces) + heading[last:]


# -- the summary never turns to the reader ------------------------------------------

_TO_READER = re.compile(
    r"\b(?:you|your|yours|yourself|yourselves|we|us|our|ours|ourselves|let's)\b"
    r"|\b(?:muslims|believers|one|everyone|people) (?:today |now )?(?:should|must|ought to|need to|have to)\b"
    r"|\b(?:should|must) (?:always|never) \b",
    re.IGNORECASE,
)


def speaks_to_reader(text: str) -> str | None:
    """The words with which a paragraph turns to the reader or gives advice, or None.

    The in-depth summary reports what the passage tells those it addresses.
    "You", "we" and "Muslims should" are the marks of a sermon or a ruling.
    """
    match = _TO_READER.search(_plain(text))
    return match.group(0) if match else None


# -- a wrong answer beside a revered name ---------------------------------------------

#: The prophets and messengers, the angels, Mary, the believers and those the
#: Quran praises, the Companions, and the revealed Books: as the named English
#: translation and a model's plain English spell them.
_REVERED_ONES = (
    r"prophets?|messengers?|apostles?|angels?|gabriel|jibr[ie]l|michael|mika'?[ie]l"
    r"|adam|eve|noah|nuh|abraham|ibrahim|ishmael|isma'?[ie]l|isaac|ishaq|jacob|ya'?qub|israel"
    r"|joseph|yusuf|moses|musa|aaron|harun|david|dawud|solomon|sulayman|job|ayyub|jonah|yunus"
    r"|zechariah|zakariyya?|john|yahya|jesus|'?isa|messiah|christ|mary|maryam|muhammad|ahmad"
    r"|lot|lut|hud|salih|saleh|shu'?ayb|elijah|elias|ilyas|elisha|idris|enoch|dhul-?kifl|ezra|uzayr"
    r"|luqman|saul|talut|'?imran"
    r"|believers?|believing (?:men|women|people)|faithful|righteous|pious|devout|patient|steadfast|grateful"
    r"|god-?fearing|god-?conscious|(?:fear|conscious of|mindful of|obey|remember|trust in|rely upon)\w* allah"
    r"|servants? of (?:allah|the most merciful)|(?:party|allies|friends) of allah|doers of good|guided"
    r"|companions?|emigrants?|helpers?|disciples?|martyrs?|muslims?"
    r"|scriptures?|books?|torah|gospel|injeel|psalms|zabur|qur'?an|koran|furqan|criterion|revelation"
)
#: The same, and Allah. In a question Allah is nearly always the one who
#: speaks or acts, so His name there says nothing about what the answers are
#: about; in an answer it does.
_REVERED_IN_QUESTION = re.compile(rf"\b(?:{_REVERED_ONES})\b", re.IGNORECASE)
_REVERED_IN_ANSWER = re.compile(rf"\b(?:allah|god|lord|creator|{_REVERED_ONES})\b", re.IGNORECASE)

#: Words of harm, punishment, sin, fault, lower rank and false belief.
_HARM = re.compile(
    r"\b(?:struck|strike|thunderbolt|lightning|earthquake|flood|drown\w*|plague|locusts?|blast|shriek"
    r"|woe|warn\w*|threat\w*|punish\w*|penalt\w*|torment\w*|tortur\w*|destroy\w*|destruction|perish\w*|ruin\w*|wip\w+ out"
    r"|curs\w+|wrath|anger\w*|angry|humiliat\w*|disgrac\w*|sham\w+|abas\w*|degrad\w*|debas\w*"
    r"|wander\w*|exile\w*|expel\w*|banish\w*|driv\w+ out|cast out|seiz\w*|overtak\w*|overtook"
    r"|kill\w*|slay\w*|slain|slew|murder\w*|crucif\w*|burn\w*|fire|hell\w*|blaze|scald\w*|chain\w*|shackl\w*"
    r"|astray|misguid\w*|misled|mislead\w*|stray\w*|losers?|doom\w*|condemn\w*"
    r"|disbeliev\w*|disbelief|unbeliev\w*|deni\w+|deny\w*|reject\w*|disobe\w*|rebel\w*|defian\w*|defy\w*"
    r"|refus\w*|arrogan\w*|proud|pride|haught\w*|boast\w*|insolen\w*"
    r"|li(?:e|ed|es|ar|ars)|lying|false\w*|invent\w*|fabricat\w*|forg(?:e|ed|es|ing|ery)|conceal\w*"
    r"|hid|hide|hides|hiding|distort\w*"
    r"|deceiv\w*|deceit\w*|decept\w*|trick\w*|cheat\w*|betray\w*|treacher\w*|hypocri\w*|pretend\w*"
    r"|sin(?:s|ned|ful|ners?)?|guilt\w*|crime\w*|criminal\w*|wrong(?:ed|doers?|doing|s)?|unjust\w*|injustice"
    r"|transgress\w*|corrupt\w*|mischief|evil\w*|wicked\w*|oppress\w*|tyran\w*|steal\w*|stole\w*|thie\w+|theft"
    r"|devour\w*|usury|interest|brib\w*|greed\w*|miser\w*|stingy|envy|envious|jealous\w*|hat(?:e|ed|red)\w*"
    r"|enmity|enem\w+|mock\w*|ridicul\w*|scorn\w*|insult\w*|slander\w*|backbit\w*"
    r"|idol\w*|calf|partners?|associat\w*|polythe\w*|pagan\w*|devils?|satan\w*|iblees|iblis|magic\w*|sorcer\w*"
    r"|mad|madness|insan\w*|possess(?:ed|ion)|fool\w*|ignoran\w*|blind\w*|deaf\w*|dumb|sealed|hard\w* hearts?"
    r"|weak\w*|coward\w*|fle[de]\w*|flee\w*|desert(?:ed|ing|ers?)|turn\w* (?:away|back)|turned their backs"
    r"|abandon\w*|forgot\w*|forget\w*|neglect\w*|heedless\w*|slip\w*|err(?:ed|or|ors)?|mistak\w*|fault\w*"
    r"|blame\w*|forbidden|unlawful|impur\w*|unclean|filth\w*"
    r"|third of three|son of (?:allah|god)|child(?:ren)? of (?:allah|god)|divine|gods?|deit\w+)\b",
    re.IGNORECASE,
)

#: Allah and the Prophet by name or title, as a whole answer or the start of one.
_ALLAH_OR_PROPHET = re.compile(
    r"^(?:the )?(?:allah|god|lord(?: of [\w' ]+)?|prophet(?: muhammad)?|messenger(?: of allah| muhammad)?|muhammad)\b",
    re.IGNORECASE,
)


def lays_on_revered(question: str, wrong_option: str) -> str | None:
    """Why a wrong answer cannot stand beside this question, by its words alone, or None.

    Refused: a word of harm or fault in the wrong answer when the answer
    names a revered one, or the question names one other than Allah; and a
    revered name in the wrong answer when the question holds a word of harm
    or fault. Either way the wrong answer, read as a reply, would put the
    two side by side. Whether the sentence that results is true of someone
    else in the passage does not matter: it is not said of them here.
    """
    question, option = _plain(question), _plain(wrong_option)
    harm_in_option = _HARM.search(option)
    revered_in_option = _REVERED_IN_ANSWER.search(option)
    beside = revered_in_option or _REVERED_IN_QUESTION.search(question)
    if harm_in_option and beside:
        return (
            f"a wrong answer puts a word of harm or fault ({harm_in_option.group(0)!r}) "
            f"beside a revered name ({beside.group(0)!r})"
        )
    harm_in_question = _HARM.search(question)
    if revered_in_option and harm_in_question:
        return (
            f"a wrong answer names a revered one ({revered_in_option.group(0)!r}) in reply to a question "
            f"about a harm or a fault ({harm_in_question.group(0)!r})"
        )
    return None


def names_as_wrong(wrong_option: str) -> str | None:
    """Why a wrong answer that names Allah or the Prophet cannot be offered, or None."""
    match = _ALLAH_OR_PROPHET.search(_plain(wrong_option).strip())
    if match:
        return f"a wrong answer is {match.group(0)!r}: neither Allah nor the Prophet is ever offered as a wrong answer"
    return None


# -- other faiths' people, and those the passage blames ------------------------------------

#: A quiz asks nothing about them and offers none of them as an answer: any
#: such question turns on what a faith holds or on what its people did or
#: will receive (seen on 10 Dec 2026: a question on what the People of the
#: Scripture would have been admitted to if they had believed). The Children
#: of Israel are not here: the stories of Moses and his people are asked about.
_OTHER_FAITHS = re.compile(
    r"\b(?:people of the (?:scripture|book|gospel|torah)|those (?:who were )?given the (?:scripture|book)"
    r"|jews?|jewish|christians?|nazarenes?|sabeans?|magians?|rabbis?|monks?|priests?|scholars of the jews"
    r"|polytheists?|idolaters?|pagans?|hypocrites?|disbelievers?|unbelievers?|those who disbeliev\w*"
    r"|those who associate\w*)\b",
    re.IGNORECASE,
)


def other_faith_named(*texts: str) -> str | None:
    """The first naming of another faith's people, or of those the passage blames, in a question's texts, or None."""
    for text in texts:
        match = _OTHER_FAITHS.search(_plain(text))
        if match:
            return match.group(0)
    return None


# -- the translator's own additions ------------------------------------------------------

_BRACKETED = re.compile(r"\[[^\[\]]*\]|\([^()]*\)")
#: Endings taken off before two words are compared, so "directly" is "direct".
_ENDINGS = ("ingly", "edly", "ing", "ly", "ed", "es", "s")


def _stem(word: str) -> str:
    # Letters only, so the "Qur'an" of a bracket and the "Quran" of a question are one word.
    word = _name_key(word.lower())
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


#: Words a bracket may hold that say nothing by themselves: the small words of
#: English, and the names a translator adds to say who is spoken to or of.
_SMALL_WORDS = frozenset(
    """
    about after again also another because been before being both could does done each even every from
    have having here into just like many more most much only other over said same saying says shall should
    some such than that their them then there these they this those though through unto upon very were what
    when where which while whom whose will with within without would your yours
    allah lord muhammad prophet messenger
    """.split()
)


def _stems(text: str) -> set[str]:
    return {
        _stem(_bare(match.group(0)))
        for match in _WORD.finditer(text)
        if len(_bare(match.group(0))) >= 4 and _bare(match.group(0)).lower() not in _SMALL_WORDS
    }


def translator_words(cited: str, *texts: str) -> str | None:
    """The first word of ``texts`` that the cited verses hold only in brackets, or None.

    ``cited`` is the named translation of the verses a question is about.
    What it puts in square brackets or parentheses is the translator's
    addition, not the verse. A question or a right answer that uses a word
    found there, and nowhere else in those verses, rests on the addition
    (seen on 10 Dec 2026: a question asked which prophet Allah spoke to
    "with direct speech", where "direct" is in brackets; and, in the live
    proof that evening, a question on 2:97 named the Book where the verse
    says "it" and only the bracket names it, spelt there with an
    apostrophe the question did not have). Words of fewer
    than four letters, the small words of English and the names a
    translator adds to say who is addressed are not looked at.
    """
    cited = _plain(cited)
    added = _stems(" ".join(_BRACKETED.findall(cited)))
    own = _stems(_BRACKETED.sub(" ", cited))
    only = added - own
    if not only:
        return None
    for text in texts:
        for match in _WORD.finditer(_plain(text)):
            word = _bare(match.group(0))
            if len(word) >= 4 and word.lower() not in _SMALL_WORDS and _stem(word) in only:
                return word
    return None


# -- the religion's own name ---------------------------------------------------------------

_RELIGION = re.compile(r"\b(?:islam|muslims?)\b", re.IGNORECASE)
_SUBMIT_VERB = frozenset({"submit", "submits", "submitted"})
_SUBMITTING = re.compile(r"\b(?:submission|submitting|submit|submits|submitted|submitters?|surrender\w*)\b", re.IGNORECASE)


def religion_glossed(text: str, verses: str) -> str | None:
    """A word of submitting in ``text`` that stands where its verses say Islam or Muslim, or None.

    ``verses`` is the named translation of the verses the text is about.
    Where the translation writes the religion's name it often explains it
    in brackets, and a summary must use the name, not the explanation (seen
    on 10 Dec 2026: "a religion other than submission to Allah" where the
    translation says the religion's name, and "one submitting to Allah"
    where it says what Abraham was). Refused: a word of submitting or
    surrender that those verses, outside their brackets, never write in
    that form, when outside their brackets they do write Islam or Muslim.
    The verb's plain forms count as one: "submits" may retell "have
    submitted"; "submitting" and "submission" must be the verses' own.
    """
    own = _BRACKETED.sub(" ", _plain(verses))
    if not _RELIGION.search(own):
        return None
    written = {match.group(0).lower() for match in _WORD.finditer(own)}
    if written & _SUBMIT_VERB:
        written |= _SUBMIT_VERB  # "submits" may retell "have submitted"
    for match in _SUBMITTING.finditer(_plain(text)):
        if match.group(0).lower() not in written:
            return match.group(0)
    return None


# -- the vocabulary of a ruling ---------------------------------------------------------

#: Words that belong to rulings: what is lawful or unlawful, how an act of
#: worship is done, shares, penalties, contracts. Words that stories and
#: praise use as often (eat, wife, army, purify, lend, inherit, witness,
#: "by permission of Allah", "trust in Allah") are left out; Prompt 10 judges
#: what a word list cannot.
_RULING = re.compile(
    r"\b(?:lawful|unlawful|legal\w*|ruling\w*|forbid\w*|forbade|prohibit\w*|permit\w*|ask\w* (?:for )?permission|allow\w*"
    r"|obligat\w*|prescrib\w*|inheritance|heirs?|bequest\w*|bequeath\w*|estate|shares? of"
    r"|penalt\w*|expiat\w*|atone\w*|compensat\w*|retribution|retaliat\w*|blood[- ]money"
    r"|ablution|wash\w*|wip(?:e|es|ed|ing)|bath\w*|menstruat\w*|clean earth|no water"
    r"|divorc\w*|waiting period|dowr\w*|bridal|marr(?:y|ies|ied|iage)\w*|wed(?:s|ded|ding|lock)?|nurs(?:e|ing)|wean\w*"
    r"|usury|interest|debts?|contracts?|pledg\w*|testimon\w*|oaths?|swear\w*|vows?"
    r"|fasts|fasting|fasted|the fast|pilgrim\w*|hajj|'?umrah|rites?|sacrificial|offering animals?|hunt\w*"
    r"|meat|swine|pork|carrion|wine|intoxic\w*|gambl\w*"
    r"|fight\w*|fought|captiv\w*|spoils|booty|treat(?:y|ies)|truce|tribute|jizyah"
    r"|shorten\w* (?:the )?prayers?|prayer of fear"
    r"|theft|thie\w+|adulter\w*|fornicat\w*|lash\w*|flog\w*|amputat\w*|cut off|stoning"
    r"|orphans?'? (?:property|wealth)|(?:property|wealth) of (?:the |an )?orphans?|trusts|entrust\w*)\b",
    re.IGNORECASE,
)


def ruling_words(*texts: str) -> str | None:
    """The first word of a ruling's vocabulary in a question (its words, its right answer), or None."""
    for text in texts:
        match = _RULING.search(_plain(text))
        if match:
            return match.group(0)
    return None
