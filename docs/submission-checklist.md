# Before you press submit

A checklist for Qasim, drawn from the build brief ("Deadline and rules",
"Testing, pre-generation and budgets", "Submission pack" and "Before pressing
submit"). Work down it once on Saturday. Lines marked **only you** cannot be
done by Claude Code.

The setup code and the demo PIN go in the submission form. Keys never do, and
nothing secret goes in a chat, the video or a screenshot.


## Where things stood on 10 Dec 2026

Written the day this checklist was made, so that nothing here is assumed done.
Cross each one off as it changes.

- Nights 1 to 8 of the one-juz-a-night plan are written, in English and in
  Urdu. The demo mosque is fixed on night 8, and its tonight page opens.
  At the end of 10 Dec 2026 nights 9 to 30 were not in `data/primers/`. The
  brief asks for all 30. `python scripts/check_bundles.py` names the nights
  that have no primer today.
- A longer summary and a quiz were written again for those eight nights late
  on 10 Dec 2026, in both languages, by AI from the named translation, under
  the final rules: checked by code and by a second AI pass (README, "What a
  reader gets"). Nights 1, 3, 5 and 7 came out with no longer summary: the
  checks kept none. What was kept was then read beside the translation by the
  AI agent that built it, and what that reading would not show is in
  `data/hidden.txt`, each line with its reason: four questions and the longer
  summaries of nights 2, 4 and 6. So night 8, the demo's tonight, shows both
  parts and is the only night with a longer summary; nights 1 to 6 show the
  quiz; night 7 shows neither. None of this is your approval or your
  refusal: you have not read them yet, and that is in part 4. This line is a
  record of that evening. If a night has been built again since, or the file
  has changed, `python scripts/check_bundles.py` has today's picture (README,
  "The demo mosque").
- The lead can now set where tonight starts as well as where it ends (README,
  "What the lead can change"). Moving the start also moves the end unless the
  end is then set, so the lead should read "If you save this" before saving.
  A range of the lead's own took about three to five minutes to appear the
  one time it was tried with the real keys.
- The line under "Night 8" on the cover says "Juz 8 of 30" only when the
  night is exactly that juz. For a range a lead has set, and for the nights
  of nine quarters on the plans that finish on the 27th or the 29th, it says
  "In juz 1 of 30" or "In juz 2–3 of 30".
- The Quran Foundation credentials in use are pre-live: surahs 1 and 2 only.
  So nights 4 to 8, the demo's tonight among them, show their verses in the
  simple script with no vowel marks, and have no play button and no "Word of
  the night". Nights 1 and 2 have all three; night 3 has them for its verses
  from surah 2. Changing this needs production access (or QUL files for the
  Uthmani script and the word data; audio comes only from the API).
- In `data/sources.json` the reciter, the four books and the fallback tafsir
  entry are still defaults marked `"confirmed": false`.
- Every licence in `data/qul/manifest.json` says "Not confirmed".
- The Replit steps in the README come from Replit's documentation and have
  not been tried.
- The wrong-PIN lock has not been tested on the published app. Until it is,
  nobody knows whether one visitor's wrong PINs lock out only that visitor
  (README, "Check the wrong-PIN lock after publishing").
- Six items are waiting in `data/review.md`: three "Word of the night"
  dictionary entries (nights 1 to 3) and three "Why it was revealed" reports
  (nights 4 and 5). `data/approved.txt` approves none of them yet, so none
  shows on a page.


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
      `{"database":"postgresql","ok":true}`.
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
      the Saheeh International translation. (At the end of 10 Dec 2026 night
      8 was the only night with this button, and nights 1 to 6 had the quiz:
      see "Where things stood". A past night with neither is expected. If
      night 8 itself has no such button, run `python scripts/check_bundles.py`
      and read its lines about `data/hidden.txt` before you record.)
- [ ] Do both again on your Mac with the keyboard alone, no mouse. Tab moves
      to the next link or button and Enter presses it. In an open sheet the
      arrow keys and Page Down scroll it, and Escape closes it and puts you
      back on the link that opened it. In the quiz, Tab to an answer, press
      Enter, Tab to **Next question**, press Enter. You should never lose
      sight of where you are: the thing in focus has a gold outline.
- [ ] Play one verse and hear it. Do this on night 1 or night 2, opened from
      "Past nights": the demo's tonight, night 8, has no play buttons while
      the Quran Foundation credentials are pre-live.
- [ ] Open one theme to "From the scholars", then "Read on in Arabic".
- [ ] Switch to Urdu. The whole page turns right to left.
- [ ] Open the large-print sheet.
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
- [ ] Set up one fresh mosque with the setup code, as a judge would. Know that
      this is real: if tonight's range for that mosque is not already written,
      the app writes it, which costs a few cents and takes a few minutes.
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

- [ ] Read every English summary and theme list.
- [ ] Read each night's longer summary on its page, in English and in Urdu.
- [ ] Read every quiz question, with its three answers, on each night's page,
      in English and in Urdu. For a list of every summary and every question
      with its ID, the three answers and the right one marked, run
      `python scripts/check_bundles.py --parts` (README, "Check the shipped
      primers"). Ask of each one: is it fair, is the marked answer what the
      verse says, and could a wrong answer mislead or give offence? To keep a
      question or a longer summary from readers, put its ID on a line of its
      own in `data/hidden.txt`; the first lines of that file say how.
- [ ] Read each night's lesson, every quote "From the scholars" and the list
      of du'as, in English and in Urdu. The same `--parts` list gives the
      lesson and each quote with its ID, and the du'a list verse by verse
      (verses that follow one another in one surah are shown and counted as
      one du'a). A line in `data/hidden.txt` keeps a lesson or a quote from
      readers by its ID, and a line `dua-<surah>-<ayah>` takes that verse off
      the du'a list on every night.
- [ ] Read `data/hidden.txt` itself. Each line there was put in by an AI
      agent, with its reason above it. At the end of 10 Dec 2026 four lines
      hid one quiz question each and three hid a whole longer summary (nights
      2, 4 and 6). For each line decide: leave it hidden, or take the line out
      so that it shows again when the app next starts. Two lines matter more
      than the rest: night 7 has no quiz only because one of its three
      questions is hidden, and the line for a question of night 8 is on the
      demo's tonight.
- [ ] Read every quote on nights 1, 2, 15 and 30, in English and in Urdu.
- [ ] Read everything in the flag report that `scripts/generate.py` printed.
      The same report for the nights already written is at the end of
      `data/review.md`.
- [ ] Run `python scripts/check_bundles.py` (README, "Check the shipped
      primers"). Its last line says `RESULT: every shipped bundle is sound.`
- [ ] Go through `data/review.md` and approve or leave hidden each item
      (README, "Approve quotes").
- [ ] Confirm or change each source in `data/sources.json`: both translations,
      the reciter, the two tafsir books, the dictionary and the book of
      occasions. Ask the mosque lead the brief's three questions if you have
      not: how the Quran is split across the nights, which tafsir to quote
      from, and whether "why it was revealed" reports should show.
- [ ] Check each licence the README lists as "Not confirmed", and whether Qaf
      and the Quran Foundation have confirmed their terms for storing and
      showing their text. **The GitHub repository stays private until they
      have.** The brief's list of what to submit does not include the code.
      If the organisers ask a finalist to show it, ask them how to share a
      private repository.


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
   Arabic". (Play the verse on night 1 or night 2: see part 3.)
4. The switch to Urdu.
5. The mosque lead moves where tonight starts or ends, then opens the prep
   sheet and the door poster.
6. "How this was made", and the rule that the AI never writes scripture.
7. One line on what comes next: live khutbah translation.

The longer summary and the quiz shipped after the brief's outline was written.
If you show them, they fit after step 2; say that AI wrote them from the named
translation, as the page itself does. As things stood at the end of 10 Dec
2026 both are on the demo's tonight, night 8 (see "Where things stood").

- [ ] The video is 4 minutes or less.
- [ ] It shows the problem first.
- [ ] No key is visible in it, and no PIN other than the demo's.

**The written note** covers:

- [ ] The Ramadan need, who the app is for, and what you learned from the
      people you asked, in their words. (only you)
- [ ] Key decisions: scripture only from sources, pinned and cited scholars, a
      mosque-set range, the story format.
- [ ] Limitations and next steps.
- [ ] Accessibility: phones first, text size, right-to-left pages, two
      languages, a large-print sheet, and a door poster for people outside the
      group chat. A whole night, the longer summary and the quiz included,
      can be read with the keyboard alone and without JavaScript, and nothing
      moves for a reader whose device asks for reduced motion.
- [ ] The AI tools, services, data and assets used. From this repository on 10
      Dec 2026 (check each against what the live app really shows):
  - Claude and Claude Code (the build), and the Anthropic API (the model named
    in `LLM_MODEL` writes the summaries, the longer summary, the themes and
    the quiz questions, and translates quotes)
  - Quran text and translations from the Quranic Universal Library (QUL) by
    Tarteel: Saheeh International (English) and Bayan-ul-Quran (Urdu)
  - The Quran Foundation API: verse audio, the Uthmani script, word data
  - Qaf: the quotes from classical books, namely Tafsir Ibn Kathir, Tafsir
    al-Sa'di, al-Mufradat fi Gharib al-Qur'an by al-Raghib al-Asfahani, and
    Asbab al-Nuzul by al-Wahidi
  - The reciter: Mishari Rashid al-`Afasy
  - Fonts: Amiri, Amiri Quran, Instrument Sans, Marcellus and Noto Nastaliq
    Urdu, all under the SIL Open Font License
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
