# Before you press submit

A checklist for Qasim, drawn from the build brief ("Deadline and rules",
"Testing, pre-generation and budgets", "Submission pack" and "Before pressing
submit"). Work down it once on Saturday. Lines marked **only you** cannot be
done by Claude Code. Read "What only you can do, in order" before part 1: it
says which of these to do first.

The setup code and the demo PIN go in the submission form. Keys never do, and
nothing secret goes in a chat, the video or a screenshot.


## Where things stood on 12 Dec 2026

Written again on 11 Dec 2026, after the last 22 nights were written, and
brought up to date on 12 Dec 2026, after the production Quran Foundation
credentials came, so that nothing here is assumed done. Cross each one off
as it changes. Where a line gives a count, `python scripts/check_bundles.py`
prints today's.

- All 30 nights of the one-juz-a-night plan are written, in English, in
  Arabic and in Urdu: 90 files in `data/primers/`. The brief asks for all
  30. The Arabic came last, on 12 Dec 2026 (see the Arabic lines below).
  The demo mosque is fixed on night 8: its tonight page opens, and its "Past nights"
  lists nights 1 to 7. Nights 9 to 30 open at the demo in two ways: from the
  list "Preview a night" on its edit page, which links every night from 1 to
  30, and by the address ending `/m/demo/night/12` for night 12 (checked on
  a running copy of the app on 11 Dec 2026). No reader's page of the demo
  links to them. Each says "A later night" on its cover. To see all 30
  listed as past nights, set up a test mosque whose first night was 31 days
  ago or earlier (README, Step 10, "To see all 30 nights on your Mac").
- Every night's file holds a quiz, and every one holds a longer summary
  except night 30 in Urdu. Both parts are written by AI from the named
  translation and checked by code and by a second AI pass (README, "What a
  reader gets"). The Urdu wording of night 30's longer summary was asked for
  four times and failed the code's checks each time, so that night has its
  longer summary in English only.
- A reader is shown less than was written, because of `data/hidden.txt`. AI
  agents read the quiz and the longer summaries of all 30 nights, and the
  lessons, the scholars' quotes and the du'a lists of nights 9 to 30, beside
  the stored translation. What they would not show is on that list, each
  line with its reason. You have not read any of it yet, and no line there
  is your approval or your refusal: that is part 4. When this was last
  brought up to date the list held 83 IDs:
  - 19 quiz questions: 4 on nights 1 to 8 and 15 on nights 9 to 30. They
    leave nights 7, 12, 14 and 24 with two questions each, and a quiz needs
    three, so those four nights show no quiz.
  - 28 paragraphs of the longer summaries: 11 on nights 1 to 6, and 17 on
    nights 9, 10, 11, 13, 14, 18, 19, 20, 27, 28 and 30. No night lost its
    longer summary to them. Night 10 is the closest: 8 of its 11 paragraphs
    are left, and one more hidden there would take its longer summary away.
  - 3 lessons, on nights 19, 23 and 24. Those nights have no lesson card.
  - 6 quotes "From the scholars": one each on nights 11, 15, 19 and 28, and
    two on night 26.
  - 22 verses taken off the du'a lists of nights 9, 10, 11, 12, 16, 19, 20,
    28 and 29. Night 10 is left with no du'a list. (Nights 14, 21, 22 and 25
    never had one.)
  - 5 lines for the overview, each hiding the words of one language: one
    sentence of night 18's short summary (2 lines, English and Urdu), the
    Urdu short line of theme 2 on night 21 (1 line), and the short line of
    theme 4 on night 30 (2 lines, English and Urdu).
- The Urdu longer summary of nights 18 and 29 has one paragraph fewer than
  the English. Code took it out when the night was built.
- Three things that the AI readers flagged in the overview could not be
  hidden at first, because the short summary and the theme lines had no ID:
  a sentence of night 18's short summary, night 21's Urdu line for theme 2,
  and night 30's line for theme 4. Since 11 Dec 2026 every sentence of a
  short summary and every theme line has an ID, one for its English wording
  and another for its Urdu wording, and the five lines above hide these
  three. Such a line hides one language only. The rest of night 18's short
  summary reads on without the sentence; a theme whose line is hidden keeps
  its title, its verses and its quotes. They are still yours to decide
  (part 4, C).
- `python scripts/check_quotes.py` compares the Quran quoted inside the book
  quotes with the stored Quran, letter by letter. On 12 Dec 2026 it read 177
  quotes and 287 pieces of quoted Quran: 284 match and 3 differ (the 27
  more than on 11 Dec are the new words' dictionary entries). Two of the
  three are hidden already. The third, in the lesson of night 12, is shown
  and waits for you (part 4, C).
- The lead can set where tonight starts as well as where it ends (README,
  "What the lead can change"). Moving the start also moves the end unless the
  end is then set, so the lead should read "If you save this" before saving.
  A range of the lead's own took about three to five minutes to appear the
  one time it was tried with the real keys.
- The line under "Night 8" on the cover says "Juz 8 of 30" only when the
  night is exactly that juz. For a range a lead has set, and for the nights
  of nine quarters on the plans that finish on the 27th or the 29th, it says
  "In juz 1 of 30" or "In juz 2–3 of 30".
- The Quran Foundation credentials are the production pair since 12 Dec
  2026, 1:21 AM Edmonton (tested at 1:35 AM: every surah, the vowelled
  script, the word data, the recitation and the surah names). Every one of
  the 30 nights, the demo's tonight among them, now shows its verses in the
  fully vowelled script, with a play button on each verse, the surahs' names
  and a "Word of the night". Until then only nights 1 and 2, and night 3's
  verses from surah 2, had them. Nights 4 to 30 got their word from
  `scripts/add_word.py`, which changed nothing else in them: every part that
  had been read is word for word as it was (README, "Add a missing word of
  the night"). Part 4, D says what is new to read.
- Arabic is the language beside English since your decision of 12 Dec
  2026, 3:42 AM Edmonton, and Urdu stays on offer. On an English page the
  language button reads العربية; a globe button beside it opens a menu of
  English, العربية and اردو. A browser set to Arabic now opens the pages in
  Arabic, as one set to Urdu already opened them in Urdu. On an Arabic page each verse stands alone, with no
  translation beside it, as you chose at 3:47 AM ("The verse alone"), and
  each book quote is shown as the book writes it, without a translation.
- All 30 nights were written in Arabic on 12 Dec 2026, each translated by AI
  from the stored English night, under rules of code that keep the AI from
  writing the Quran's own words (README, "Generate more nights", "The
  Arabic nights"). It took 153 model calls, $2.99 and no Qaf search. As
  written, nights 6, 11, 27 and 28 have no longer summary in Arabic and
  night 7 has no Arabic quiz; the English and the Urdu of those nights are
  as they were. AI readers read the Arabic that day, beside the verses, and
  `data/hidden.txt` holds 73 lines for what they would not show in Arabic
  (26 of them for wording that echoes the night's own verses). With them,
  nights 3, 10 and 18 lose their Arabic longer summary too, and nights 2,
  6, 10, 11, 12, 14, 24 and 28 show no Arabic quiz. You have not read any
  of the Arabic (part 4, F).
- In `data/sources.json` the reciter, the four books and the fallback tafsir
  entry are still defaults marked `"confirmed": false`. The Arabic entry
  names no translation (id 0, which means none), as you chose; it is marked
  `"confirmed": false` as well, for you to set once you are sure.
- Every licence in `data/qul/manifest.json` says "Not confirmed".
- The Replit steps in the README come from Replit's documentation and have
  not been tried.
- The wrong-PIN lock has not been tested on the published app. Until it is,
  nobody knows whether one visitor's wrong PINs lock out only that visitor
  (README, "Check the wrong-PIN lock after publishing").
- Forty items are waiting in `data/review.md`: thirty "Word of the night"
  dictionary entries (one on each night) and ten "Why it was revealed"
  reports (two on night 4, and one each on nights 5, 9, 11, 14, 18, 22, 24
  and 26). `data/approved.txt` approves none of them yet, so none shows on a
  page.
- What the building has cost, from the call logs (`data/cost_report.md`):
  40.45 US dollars and 354 Qaf searches in all. Nights 9 to 30 took 17.19
  dollars and 197 searches of that, and the words of the night added on 12
  Dec 2026 took 0.93 dollars and 26 searches. One night written fresh, in
  English and Urdu, comes to about 79 cents on average. The 30 Arabic
  nights took $2.99 more in 153 model calls, with no search; that run is not
  in `data/cost_report.md` yet. Arabic adds about 10 cents to a night written
  fresh, so a night in all three languages comes to about 90 cents.
- The AI readers also kept longer notes of smaller things they did not hide,
  under the heading "For Qasim's eye". Those notes are not in this
  repository. They are with the Claude Code session that built the nights:
  ask it for them before that session is closed.


## What only you can do, in order

Five things are yours alone. Each one changes what the next one works on, so
do them in this order. The boxes for steps 1 to 4 are in part 4, under the
letters given here.

1. **Read `data/hidden.txt` and decide each line** (part 4, A).
2. **Read the quotes waiting in `data/review.md`**, and put the IDs you
   approve in `data/approved.txt` (part 4, B).
3. **Make the choices that are yours** (part 4, C): the books and the
   reciter, harsh wording, what belongs on a du'a list, and the three things
   in the overview that are hidden for now.
4. **Read what the production keys brought** (part 4, D): the word of the
   night on nights 4 to 30. Nothing has to be built again. Then **the
   Arabic** (part 4, F), as far as you read Arabic.
5. **Publish**, or republish if the app is live already (README, "Put it on
   Replit" and "Update the live app later"). Then do part 3 on the live app.

Three things to know about this order:

- The app reads `data/hidden.txt` and `data/approved.txt` when it starts. So
  nothing you decide in steps 1 to 4 reaches the live app before step 5, and
  after you submit there is no republish (part 8).
- One choice in step 3 undoes steps 1 and 2. Changing a translation or a
  tafsir author means every night is written again (README, "Change a named
  source"), and the new nights have to be read from the start. If you
  already think you want another book, settle that first.
- The words of the night added on 12 Dec 2026 bring 27 of the 40 quotes in
  step 2, so steps 2 and 4 can be done together, night by night.


## 1. The deadline (only you)

- [ ] Confirm in the BuildGood Discord whether "Sunday midnight EST" means the
      start or the end of Sunday 13 Dec. The brief does not record which. Read
      as the start of Sunday, it is Saturday 12 Dec at 11:00 PM in Edmonton.
- [ ] The plan in the brief is safe either way: features frozen at noon on
      Saturday 12 Dec, submitted by 9:00 PM Edmonton time that day.
- [ ] Read the BuildGood FAQ and Discord once more before submitting, in case
      a rule changed.


## 2. What goes to the judges

Four things, and a declaration of the tools used.

- [ ] **A live link.** The public `https://` address of the published app.
- [ ] **A way in.** The demo mosque's address (the public address followed by
      `/m/demo/tonight`), its edit PIN (`DEMO_PIN`), and the setup code
      (`SETUP_CODE`) for a judge who wants to set up a fresh mosque.
- [ ] **A demo video**, 4 minutes at most; aim for 3. (only you)
- [ ] **A written note.** Claude Code can draft it; you check and send it.
- [ ] **The tools used, declared** (the list is in part 6).


## 3. Check the live app

Do these in a private window, and again on a phone that is not signed in to
Replit.

- [ ] The live link opens the home page.
- [ ] The live link followed by `/healthz` shows
      `{"database":"postgresql","ok":true}`. (Just after a start it can show
      `{"ok": true, "starting": true}` instead, and a page can say "Taraweeh
      Primer is starting": the app is still loading. Wait a few seconds and
      load it again.)
- [ ] Paste the live link into a chat (WhatsApp or iMessage) without sending
      it. A preview should appear with the app's name and a picture of a moon
      in a ring. If the picture is missing, check that `BASE_URL` in the
      published app's secrets is the live address. (This could not be tried
      before publishing: the chat app has to reach the live address.) Do the
      same with the demo mosque's link: its picture names night 8 and where
      the night starts and ends.
- [ ] The demo mosque opens on night 8, and night 8 has a written primer.
- [ ] The demo mosque has past nights: "Past nights" lists nights 1 to 7, and
      each opens.
- [ ] Tap through all six cards of tonight.
- [ ] On the last card, open **Test yourself** and answer every question.
      After each choice the page shows the verse the answer comes from. At the
      end it gives a number and no grade.
- [ ] Go back to the Summary card of tonight (night 8) and open **Read the
      longer summary**. Read to its end, close it, and open it again: it
      opens where you left it. Its first lines say it was written by AI from
      the Saheeh International translation. (On 11 Dec 2026 every one of
      nights 1 to 8 had this button, and all of them but night 7 had the
      quiz: see "Where things stood". If night 8 itself lacks either button,
      run `python scripts/check_bundles.py` and read its lines about
      `data/hidden.txt` before you record.)
- [ ] Do both again on your Mac with the keyboard alone, no mouse. Tab moves
      to the next link or button and Enter presses it. In an open sheet the
      arrow keys and Page Down scroll it, and Escape closes it and puts you
      back on the link that opened it. In the quiz, Tab to an answer, press
      Enter, Tab to **Next question**, press Enter. You should never lose
      sight of where you are: the thing in focus has a gold outline.
- [ ] Play one verse and hear it. Every night has play buttons since 12 Dec
      2026, the demo's tonight, night 8, among them. (The recording comes
      from the Quran Foundation's site, so this is the one check that needs
      the published app and a network.)
- [ ] Open one theme to "From the scholars", then "Read on in Arabic".
- [ ] Tap **العربية** at the top. The whole page turns right to left and is
      in Arabic. Check four things on the demo's tonight: each verse stands
      alone on its paper panel, with no translation beside it; a quote
      "From the scholars" is the book's own Arabic, with no translation under
      it; the line about AI on the Summary card, the themes, the longer
      summary and the quiz says the AI wrote it in English and translated it
      into Arabic; and the quiz (اختبر نفسك, "Test yourself") shows the
      verse alone after each answer. Then tap the globe button beside the
      language button: the menu lists English, العربية and اردو, with a tick
      on العربية. Choose اردو (the page turns to Urdu), then English.
- [ ] On a phone whose own language is set to Arabic, open the demo's link in
      a private window: it opens in Arabic. (Any choice made with the button
      or the menu is remembered by that browser and wins over the phone's
      language.)
- [ ] Open the large-print sheet, in English and in Arabic. The Arabic
      type sizes were estimated and have not been printed: print one Arabic
      sheet and look at it.
- [ ] Open the demo's edit page (address ending `/m/demo/edit`) with the demo
      PIN. Move where tonight starts, then where it ends: each time the page
      shows "What this would do" and saves nothing. Notice that moving the
      start moved the end as well, until you set the end yourself. Click in
      an ayah box and press Return: the page shows the same thing, with no
      error.
- [ ] On the same page, type an end far past the start (three juz on, say).
      The page says "That is too far for one night" and names the furthest
      ayah allowed.
- [ ] From the edit page, open the prep sheet and the door poster. The poster's
      QR code opens the demo mosque on a phone.
- [ ] Open "How this was made".
- [ ] Set up one fresh mosque with the setup code, as a judge would, and
      leave the plan on "One juz a night". All 30 nights of that plan are
      written, so the app writes nothing and nothing is spent. On the other
      two plans, whose nights of nine quarters are not written, or when a
      lead moves a range, it is real: the app writes tonight and tomorrow
      wherever that range is not written yet, in all three languages, which
      costs about 90 cents a night (79 cents for English and Urdu on average
      in `data/cost_report.md`, and about 10 for Arabic) and takes a few
      minutes. The daily limits are in the README, "Set up the first
      mosque".
- [ ] See that nights 9 to 30 are on the live app. On the demo's edit page,
      the list "Preview a night" links every night: open three or four
      after night 8. Each says "A later night" on its cover. Then set up a
      second mosque in the same way, with a first night 31 days ago or
      earlier: its page says "Khatm complete" and lists every night from 30
      down to 1. Open three or four of them. (Both were tried on a copy of
      the app on 11 Dec 2026, not on Replit.)
- [ ] Nothing unfinished is visible anywhere: no placeholder text, no dead
      link, no feature that is half there.
- [ ] In Replit's Publishing pane, the Logs of the last start say
      `Database: PostgreSQL, from DATABASE_URL.` and carry no warning line.
- [ ] The wrong-PIN lock is tested: both tests in the README's "Check the
      wrong-PIN lock after publishing" pass. (only you: it needs a phone on
      mobile data and the published app.) Do it early. It locks the demo's
      PIN page for 15 minutes for the networks you test from, and a change to
      `TRUSTED_PROXY_HOPS` needs a Republish, which is not allowed after you
      submit.


## 4. Content only you can approve (only you)

AI agents have read the nights and hidden what they would not show. That
helps with the reading. It is not an approval, and nothing below is done
until you have done it. It is a great deal of reading: 30 nights in three
languages. Whatever you have not read when you submit is on the page on the
strength of the AI readings alone, and that belongs under "Limitations" in
the written note (part 6).

`python scripts/check_bundles.py --parts` prints, night by night, the short
summary sentence by sentence, each theme's short line, the lesson, the
scholars' quotes, the du'a list, the longer summary paragraph by paragraph
and the quiz, each with its ID, and marks `HIDDEN` what the hide list keeps
back (README, "Check the shipped primers"). A theme's title has no ID and
is not in that list: read the titles on the page. To read the nights as
pages, use the test mosque that lists all 30 (README, Step 10).

### A. The hide list

- [ ] Read `data/hidden.txt` from top to bottom. Each line there was put in
      by an AI agent, with its reason above it. For each line decide: leave
      it hidden, or take the line out so that it shows again when the app
      next starts. What the file held on 11 Dec 2026 is under "Where things
      stood". These lines change the most:
  - Nights 7, 12, 14 and 24 have no quiz only because hidden questions leave
    each with two, and a quiz needs three. One line taken out gives a night
    its quiz back. (Night 14 has two hidden lines. Either gives the English
    quiz back; only `quiz-16-97-e6c7e43d` gives the Urdu one back.) These
    lines hide the same questions in Arabic, where they also leave night 28
    without a quiz (its Arabic quiz has one question fewer). Night 7 has no
    Arabic quiz whatever the file says: only two of its questions passed the
    Arabic checks.
  - `quiz-6-161-8b25f6c8` is a question of night 8, the demo's tonight.
  - Nights 19, 23 and 24 have no lesson card because their lesson is hidden.
  - Three lines hide a thing in every language for a fault in the Urdu
    alone, and want someone who reads Urdu: `quiz-11-75-2449c99c`,
    `quiz-49-7-b1d1b6bc` and `deeper-26-192-26-227-a2fbe0a6`. They were
    written when a line could not name a language, so they hide the English
    and the Arabic too. Since 12 Dec 2026 a line that begins with a
    language code hides in that language only: `ur:` in front of one of
    these would keep it from Urdu readers and give it back to the others.
    That is your call.
  - Seventeen lines hide paragraphs of the longer summaries of nights 9 to
    30. Night 10 is one hidden paragraph away from losing its longer
    summary.
  - The five `brief-` and `gist-` lines of 11 Dec 2026, near the end of
    the file, hide words of the overview in one language each. Taking one
    out brings back that language's wording only. They are the three things
    in part C below.
- [ ] Read every English summary and theme list.
- [ ] Read each night's longer summary on its page, in English and in Urdu.
- [ ] Read every quiz question, with its three answers, on each night's page,
      in English and in Urdu. Ask of each one: is it fair, is the marked
      answer what the verse says, and could a wrong answer mislead or give
      offence? To keep a question, a paragraph or a whole longer summary
      from readers, put its ID on a line of its own in `data/hidden.txt`;
      the first lines of that file say how. A sentence of a short summary
      and a theme's short line can be kept back in the same way, with one
      line for each language. To keep something from Arabic readers only,
      see part F.
- [ ] Read each night's lesson, every quote "From the scholars" and the list
      of du'as, in English and in Urdu. The `--parts` list gives the lesson
      and each quote with its ID, and the du'a list verse by verse (verses
      that follow one another in one surah are shown and counted as one
      du'a). A line in `data/hidden.txt` keeps a lesson or a quote from
      readers by its ID, and a line `dua-<surah>-<ayah>` takes that verse off
      the du'a list on every night.
- [ ] Read every quote on nights 1, 2, 15 and 30, in English and in Urdu.
- [ ] Read the flag report at the end of `data/review.md`. It covers all 30
      nights: failed checks, dropped items, and each sentence or paragraph
      that code took out of a longer summary, with the reason.
- [ ] Run `python scripts/check_bundles.py` (README, "Check the shipped
      primers"). Its last line says `RESULT: every shipped bundle is sound.`
      Just above the summary it lists any ID in `data/hidden.txt` that
      matches nothing; on 11 Dec 2026 there was none.

### B. The quotes waiting for approval

- [ ] Go through `data/review.md`: forty items on 12 Dec 2026, listed
      under "Where things stood". Twenty-seven of them came with the words
      of the night added that day (part D). For each, check the Arabic
      against the linked source and read both translations (README,
      "Approve quotes").
      To approve one, copy its ID onto a line of its own in
      `data/approved.txt`. To refuse one, do nothing: it stays hidden. An
      approved "Why it was revealed" report shows only at a mosque whose lead
      has switched those reports on. One ID approves the quote in all three
      languages; an Arabic page shows it as the book writes it, with no
      translation.

### C. The choices that are yours

Nothing here has been decided for you. Each line says what is known.

- [ ] **The books and the reciter.** Confirm or change each source in
      `data/sources.json`: both translations, the reciter, the two tafsir
      books, the dictionary and the book of occasions. Ask the mosque lead
      the brief's three questions if you have not: how the Quran is split
      across the nights, which tafsir to quote from, and whether "why it was
      revealed" reports should show. Two things to know. Changing a
      translation or a tafsir author means every night is written again.
      And the one entry for Tafsir Ibn Kathir on Qaf stands for four
      printings of the book (the links on the pages open four different
      books), so the volume number beside a quote is that printing's own and
      cannot be compared from night to night.
- [ ] **Harsh wording.** A classical book, faithfully translated, sometimes
      speaks harshly, and whether a mosque's page shows such words is your
      call, not an AI's. The hide list leaves one such case to you by name:
      the quote on 60:4 on night 28 (`deeper-60-1-61-14-fb2cdf15`), hidden
      for now, with the reason above its line. Read the quotes that are
      shown with the same question in mind.
- [ ] **What belongs on a du'a list.** The AI picks the verses for the list
      from the translation, and code checks only that they lie inside the
      night. The readers found that it also picks verses in which someone
      speaks to the Lord and asks for nothing: a question, a complaint, a
      pledge. On nights 9 to 30 they took 22 such verses off, and left one
      question to you by name: whether a prophet's prayer against his people
      belongs on the list (night 29: 71:24 and 71:26 to 71:28 are still on
      it). `data/hidden.txt` records no such reading of the du'a lists of
      nights 1 to 8.
- [ ] **Three things in the overview, hidden for now.** They are in the
      short summary and the theme lines. Each is hidden by a line near the
      end of `data/hidden.txt`, one line for each language it is hidden in.
      For each: leave it hidden, or take its line out so that it shows again. A
      line only hides. Short of writing the night again, nothing in the app
      can change the wording; ask Claude Code what that would take before
      you decide. The Arabic of nights 18 and 30 was translated from the
      English, so it may say what the English says. These lines do not hide
      the Arabic wording, which has IDs of its own: `--parts` shows, under
      each night's `.ar.json` file, whether a line of the AI readers hides it.
  - Night 18, the short summary, in English and in Urdu. It says of Noah,
    of later messengers and of Moses and Aaron that their peoples rejected
    them and were destroyed. Read 23:45 to 23:48 beside it. The AI reader
    found that the stored translation says this of "Pharaoh and his
    establishment" (23:46), not of the people of Moses and Aaron. That one
    sentence is hidden in both languages (`brief-23-1-25-20-1c4cfc7f` is
    the English, `brief-23-1-25-20-5ddf7abf` the Urdu). The sentence after
    it does not lean on it, and the summary reads on.
  - Night 21, theme 2 (30:1 to 30:60), in Urdu only. The AI reader found
    that its short line begins with words that mean "a promise to the
    Romans", where the English has "Byzantine promise". Read 30:2 to 30:6
    beside it: the reader's point is that the verses give Allah's promise of
    what will happen, and do not say a promise was made to them. It wants
    someone who reads Urdu. The Urdu line is hidden
    (`gist-30-1-30-60-d2941cb6`); the English line is shown.
  - Night 30, theme 4 (93:1 to 104:9), in English and in Urdu. Its short
    line includes the words "first revelation". That phrase is nowhere in
    the stored English translation, so it comes from outside it. The AI
    reader knew of nothing wrong in it and listed it for the rule only. It
    is hidden in both languages (`gist-93-1-104-9-3d2bf399` is the English,
    `gist-93-1-104-9-8422d60c` the Urdu). If you find nothing wrong in it,
    these two are the first lines to take out.
- [ ] **A reading inside the lesson of night 12**
      (`lesson-11-41-55cd4fa1`). The book's sentence quotes verse 11:41 as
      stored and then gives a second reading of two words. It is shown.
      Whether it stays is yours (README, "Check the shipped primers").
- [ ] **The passages behind "Read on in Arabic".** Run
      `python scripts/check_quotes.py --read-on`. On 12 Dec 2026 it listed
      188 pieces of quoted Quran in those longer passages that do not match
      the stored text letter for letter: 166 on 11 Dec, and 22 more in the
      passages of the new words' dictionary quotes. The agent that wrote the
      check judged most of them to be the Quran's older spelling; nobody has
      sorted them. It named four to look at first, as leads and not as
      findings: 12:101 under `deeper-12-102-12-111-c883875a` (night 13),
      27:70 under `lesson-27-62-8f6f15f3` (night 20), what appears to be
      39:23 under `deeper-39-1-39-31-49a3baef` (night 23), and 40:45 under
      `deeper-40-1-40-56-63d86d0e` (night 24). None of the four is on a
      card: a reader meets them only after opening "Read on in Arabic".

### D. What the production keys brought

On 12 Dec 2026 the production Quran Foundation credentials came, and every
night now has the fully vowelled script, play buttons, the surahs' names and
a "Word of the night" (README, "The demo mosque"). Nothing was written again:
the word was added to nights 4 to 30 by `scripts/add_word.py`, and every part
of those nights that the AI readers had read is word for word as it was.
Nothing has to be rebuilt. What is new, and yours to read:

- [ ] **The word of the night on nights 4 to 30**, in English and in Urdu.
      On the page it is the Arabic word, its meaning from the stored word
      list, its verse, and one short line, written by AI, saying why the word
      matters tonight. Two AI readers read those lines on 12 Dec 2026 and
      26 of the 60 (12 English, 14 Urdu) are hidden in `data/hidden.txt`,
      each with its reason: the word still shows on those nights, without
      the line. Read the lines still shown beside the verse, and the reasons
      for the hidden ones. `python scripts/check_bundles.py --parts` prints
      every line with its `why-` ID and marks the hidden ones; to hide
      another, add its ID, and to show a hidden one again, take its line
      out. (The reading pack in `/mnt/project-files/all-30-nights/` was made
      before 12 Dec 2026 and has no word on these nights.)
- [ ] **The 27 dictionary quotes that came with them** are in
      `data/review.md` with the others (part B). Each one stays hidden until
      you approve its ID. Eight of them are also in `data/hidden.txt`
      because a reader found their translation at fault, so approving one of
      those shows nothing until its line there is taken out.
- [ ] **On the published app**, the three Quran Foundation secrets hold the
      production pair, with `QF_ENV` set to `production` (README, "Replit
      step 4"). The 30 written nights do not need them: their files carry
      what their pages show. A night the app writes itself does: a lead's
      own range, or a plan whose nights are not written yet.

One rule follows, for Claude Code more than for you: a night that has been
read is never built again with `--force` without need. Since the stored
Quran holds the vowelled script, a forced rebuild of nights 3 to 30 would
ask for the lesson, the "Why it was revealed" reports and every Urdu line
afresh, and what came back would be unread (README, "Generate more nights",
"Before you build a night again").

### E. Licences and terms

- [ ] Check each licence the README lists as "Not confirmed", and whether Qaf
      and the Quran Foundation have confirmed their terms for storing and
      showing their text. **The GitHub repository stays private until they
      have.** The brief's list of what to submit does not include the code.
      If the organisers ask a finalist to show it, ask them how to share a
      private repository.

### F. The Arabic nights

All 30 nights were written in Arabic on 12 Dec 2026 and read that day by AI
readers, beside the verses, not by you. Everything the AI wrote in them is a
translation into Arabic of the English night: the short summary, the
themes, the notes, the longer summary, the quiz and the line under the word
of the night. The verses and the book quotes are not translations: code
copies them from the stored Quran and the stored passages, as on the
English pages. Read as much as you can, as far as you read Arabic; what you
have not read belongs under "Limitations" in the written note.

- [ ] On your Mac, open the test mosque that lists all 30 nights (README,
      Step 10) and tap **العربية**. On a few nights, read the short summary,
      the themes, the longer summary and the quiz beside the verses, as in
      part A. Look at the line under the word of the night too.
- [ ] Read the lines the AI readers added for the Arabic, each with its
      reason: 73 lines in `data/hidden.txt`, after the line "The Arabic
      nights (written 12 Dec 2026)". For each, decide as
      in part A: leave it, or take it out.
- [ ] Know what is missing in Arabic as written: nights 6, 11, 27 and 28
      have no longer summary, because the AI's Arabic kept repeating the
      verses' own words and code left it out; night 7 has no quiz; and
      eight nights have a paragraph or more fewer than the English
      (README, "The demo mosque"). Nothing can bring these back short of
      writing those nights again in Arabic, and what came back would have to
      be read again: ask Claude Code what that would take before deciding.
- [ ] Look at the interface words in Arabic (the buttons, the card names,
      "How this was made"). AI wrote them and no native speaker has read
      them. In Arabic the app is called موجز التراويح and a primer is موجز.
      On an Arabic page a surah's meaning, and the meaning of the word of
      the night, are shown in English: the stored surah names and the word
      list have no Arabic meanings.
- [ ] **To hide something in Arabic only**, run
      `python scripts/check_bundles.py --parts`, find the thing under the
      night's `.ar.json` file, copy its ID and put it on a line of its own in
      `data/hidden.txt` with `ar:` in front of it, for example
      `ar:quiz-<surah>-<ayah>-<8 characters>`. Do this for a quiz question
      (`quiz-`), a paragraph of the longer summary (`para-`) or a whole
      longer summary (`detail-`), and for a lesson, a quote or a du'a verse
      as well. Without `ar:` the line hides the English and the Urdu too.
      A sentence of the short summary (`brief-`), a theme's short line
      (`gist-`) and the line under the word (`why-`) already have an ID for
      the Arabic wording alone: copy the one under the `.ar.json` file as it
      is, with no `ar:`. Then run `python scripts/check_bundles.py`: it must
      still end `RESULT: every shipped bundle is sound.` and list no line
      that matches nothing.


## 5. Testers (only you)

- [ ] Three testers on Saturday afternoon. Each does five things: open the
      link, read tonight, switch language, find where the lesson came from,
      and play a verse.
- [ ] Note where each one hesitates, and decide before noon's freeze what, if
      anything, to change.


## 6. The video and the written note

**The video** (4 minutes at most; show the problem first; show only features
that shipped). The brief's outline:

1. The problem in one line: an hour of Quran that many people cannot follow.
2. A reader opens the mosque's link from a chat and taps through the six cards.
3. One verse played; one theme opened to "From the scholars", then "Read on in
   Arabic". (Night 8 has play buttons since 12 Dec 2026: see part 3.)
4. The switch to Urdu.
5. The mosque lead moves where tonight starts or ends, then opens the prep
   sheet and the door poster.
6. "How this was made", and the rule that the AI never writes scripture.
7. One line on what comes next: live khutbah translation.

Since 12 Dec 2026 the language button on an English page goes to Arabic,
not to Urdu, so step 4 becomes the switch to Arabic. It can show a verse
standing alone and a book quote in its own Arabic, then the globe menu, to
show that Urdu is still there.

The longer summary and the quiz shipped after the brief's outline was written.
If you show them, they fit after step 2; say that AI wrote them from the named
translation, as the page itself does. On 11 Dec 2026 both are on the demo's
tonight, night 8 (see "Where things stood").

A shot-by-shot draft of this video, with the button to tap at each step and
words you could say, is the Claude Doc "Layali: demo video script
(draft)": https://claude.ai/artifact/18p7QGP4gUZyGcD2yyw5EE . Its button names
were checked against the demo's pages on 11 Dec 2026, and again on 12 Dec
2026, when night 8 gained its play buttons, surah names and word of the
night. Its language step may predate Arabic. Check them again on the
published app before you record.

- [ ] The video is 4 minutes or less.
- [ ] It shows the problem first.
- [ ] No key is visible in it, and no PIN other than the demo's.

**The written note** covers:

- [ ] The Ramadan need, who the app is for, and what you learned from the
      people you asked, in their words. (only you)
- [ ] Key decisions: scripture only from sources, pinned and cited scholars, a
      mosque-set range, the story format.
- [ ] Limitations and next steps.
- [ ] Accessibility: phones first, text size, right-to-left pages, three
      languages (English, Arabic and Urdu, with a page opening in the
      browser's own language), a large-print sheet, and a door poster for
      people outside the group chat. A whole night, the longer summary and the quiz included,
      can be read with the keyboard alone and without JavaScript, and nothing
      moves for a reader whose device asks for reduced motion.
- [ ] The AI tools, services, data and assets used. From this repository on 11
      Dec 2026 (check each against what the live app really shows):
  - Claude and Claude Code (the build, and the AI agents' readings of the
    nights), and the Anthropic API (the model named in `LLM_MODEL` writes
    the summaries, the longer summary, the themes and the quiz questions,
    translates them into Arabic and Urdu, and translates quotes into English
    and Urdu)
  - Quran text and translations from the Quranic Universal Library (QUL) by
    Tarteel: Saheeh International (English) and Bayan-ul-Quran (Urdu). Arabic
    pages show the verse alone, with no translation
  - The Quran Foundation API: verse audio, the Uthmani script, word data
  - Qaf: the quotes from classical books, namely Tafsir Ibn Kathir, Tafsir
    al-Sa'di, al-Mufradat fi Gharib al-Qur'an by al-Raghib al-Asfahani, and
    Asbab al-Nuzul by al-Wahidi
  - The reciter: Mishari Rashid al-`Afasy
  - Fonts: Noto Sans Arabic, Amiri, Amiri Quran, Instrument Sans, Marcellus,
    Noto Nastaliq Urdu and DigitalKhatt IndoPak, all under the SIL Open Font
    License, and KFGQPC HAFS Uthmanic Script, under the King Fahd Complex's
    own licence (free to use and share, never modified)
  - Replit (hosting) and GitHub (the code)


## 7. Build in public (only you)

- [ ] Every build-in-public post is listed with its link and its view count.
- [ ] A screenshot of each is saved.


## 8. Press submit, then leave it alone

- [ ] Everything in parts 1 to 7 is ticked.
- [ ] Submit.
- [ ] After submitting, change nothing in the app or its code until the winners
      are announced. That means no Republish on Replit and no new commits to
      the repository.
- [ ] Keep the published app running, and leave the keys, the setup code and
      the demo PIN as they are, until the winners are announced: the judges
      open the app after you submit. (This line is not in the brief. It follows
      from the rule above.)
