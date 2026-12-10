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

- Only nights 1 and 2 are written. The demo mosque is fixed on night 8, so its
  tonight page says "not written yet" until nights 3 to 8 at least exist. The
  brief asks for all 30 nights of the one-juz-a-night plan.
- The Quran Foundation credentials in use are pre-live: surahs 1 and 2 only.
  Nights past surah 2 need production access (or QUL files for the Uthmani
  script and the word data; audio comes only from the API).
- In `data/sources.json` the reciter and the four books are still defaults
  marked `"confirmed": false`.
- Every licence in `data/qul/manifest.json` says "Not confirmed".
- The Replit steps in the README come from Replit's documentation and have
  not been tried.
- Two "Word of the night" dictionary entries are waiting in `data/review.md`.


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
- [ ] The demo mosque opens on night 8, and night 8 has a written primer.
- [ ] The demo mosque has past nights: "Past nights" lists nights 1 to 7, and
      each opens.
- [ ] Tap through all six cards of tonight.
- [ ] Play one verse and hear it.
- [ ] Open one theme to "From the scholars", then "Read on in Arabic".
- [ ] Switch to Urdu. The whole page turns right to left.
- [ ] Open the large-print sheet.
- [ ] Open the demo's edit page (address ending `/m/demo/edit`) with the demo
      PIN. Move tonight's end ayah: the page shows what would change and saves
      nothing.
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


## 4. Content only you can approve (only you)

- [ ] Read every English summary and theme list.
- [ ] Read every quote on nights 1, 2, 15 and 30, in English and in Urdu.
- [ ] Read everything in the flag report that `scripts/generate.py` printed.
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
   Arabic".
4. The switch to Urdu.
5. The mosque lead moves tonight's end ayah, then opens the prep sheet and the
   door poster.
6. "How this was made", and the rule that the AI never writes scripture.
7. One line on what comes next: live khutbah translation.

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
      group chat.
- [ ] The AI tools, services, data and assets used. From this repository on 10
      Dec 2026 (check each against what the live app really shows):
  - Claude and Claude Code (the build), and the Anthropic API (the model named
    in `LLM_MODEL` writes summaries and themes and translates quotes)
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
