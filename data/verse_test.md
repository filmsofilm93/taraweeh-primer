# The verse test

Run by `scripts/verse_test.py` on 10 Dec 2026, 08:52 UTC. Nothing here was typed by hand: each verse comes from the stored Quran and each passage from Qaf.

**The question.** Given a verse's Arabic text, does a Qaf search find the commentary on that very verse?

**The search.** The verse's simple Arabic text, filtered to one book, Tafsir Ibn Kathir by Ibn Kathir (Qaf book id `cd1ff48a-10ae-54b3-9657-3ec0636709a4`), and to the genre `quran-commentary`. The top 5 results were asked for; the top one is judged.

## Result

**10 of 10 verses passed. The pass mark is 8, so lessons use Qaf:** a search with the verse's own Arabic text, filtered to the pinned tafsir book, lands on that book's commentary on the verse.

Qaf searches this run sent: 0 (saved answers cost nothing). The app's count for the last seven days: 10 of its stop at 2,000.

## What else this run showed

- **Qaf holds this one book in 4 printings** (turath.io book numbers 1503, 1509, 8473, 23604). 38 of the 40 lower results quote the same verse, mostly the same place in another printing. So the results after the first are near-copies, and the volume and page in a citation depend on which printing ranks first.
- **A passage is a stretch of running text (664 to 1,620 characters in this run), not one verse's commentary.** It can begin in the commentary on the verse before. In 3 of 10 top passages the verse is first quoted more than 200 characters in (2:2 at character 438 of 1,099; 2:255 at character 766 of 1,245; 2:286 at character 286 of 664). The commentary on a verse starts where the verse is quoted and runs on into the next passages, so a lesson should be picked from there on, not from the top of the passage.

## How a pass is decided

A verse passes when two things both hold, decided in code (`judge()` in scripts/verse_test.py):

1. **The verse is quoted.** The top passage contains the verse: 25 of its consonants in a
   row (the whole verse, if it is shorter), or 60% of the verse in stretches of 8 or more.
   Or it does not, but one of the two passages just before it does and the next verse has not
   been quoted since: then the top passage is the continuation of that verse's commentary.
2. **It is the verse's own place in the book.** The passage or its neighbours (5 each side) also
   quote the verse before or the verse after. A tafsir walks through the verses in order, so this
   tells the verse's own commentary from a place that only cites the verse while explaining another.

Texts are compared by their consonants only: the book prints verses with vowel marks and often in
Quran spelling, the stored simple text has neither, so the marks, the hamzas and the letters alif,
waw and ya are left out on both sides. This is a mechanical check. The passages are printed below
so that Qasim can judge each one by eye.

## Round 1: the verse text alone

| Verse | Words | Result | Top passage | Printing | Verse quoted in result no. |
| --- | --- | --- | --- | --- | --- |
| 1:2 | 4 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 131 | 8473 | 1 |
| 1:5 | 4 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 48 | 23604 | 1 |
| 2:2 | 7 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 161 | 8473 | 1 |
| 2:21 | 12 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 194 | 8473 | 1 |
| 2:30 | 28 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 325 | 1503 | 1 |
| 2:43 | 7 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 151 | 23604 | 1 |
| 2:153 | 11 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 336 | 23604 | 1 |
| 2:183 | 15 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 52 | 1503 | 1 |
| 2:255 | 50 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 429 | 1509 | 1 |
| 2:286 | 49 | PASS | Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 569 | 23604 | 1 |

### 1:2: PASS

- The verse (4 words, simple script, from the stored Quran):
  > الحمد لله رب العالمين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 131
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 131
  - On Qaf: https://qaf.ai/passages/8d57ae6d-ef8c-5049-a671-94b14d769543
  - The printed page: https://app.turath.io/book/8473?print_page=1%2C131
- First 200 characters of the passage (1,478 characters in all):
  > وحكى القرطبي عن طائفة أنهم قالوا: قول العبد: الحمد لله رب العالمين، أفضل من قول: لا إله إلا الله؛ لاشتمال الحمد لله رب العالمين على التوحيد مع الحمد، وقال آخرون: لا إله إلا الله أفضل لأنها الفصل بين ا
- Found in the passage: 14 of the verse's 14 consonants (100%), the longest unbroken stretch 14, starting at character 47.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 197 (printing 1503): quotes the verse. https://qaf.ai/passages/51c5d139-de76-502e-92d4-59cc4280db53
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 192 (printing 1503): quotes the verse. https://qaf.ai/passages/a2b66ebe-dc26-5a70-b2fc-2de3213ba3f7
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 42 (printing 23604): quotes the verse. https://qaf.ai/passages/09651f1a-4ff2-5e35-bb98-1fee17743aa0
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 129 (printing 8473): quotes the verse. https://qaf.ai/passages/8ec0500a-fbb9-5bfa-8ec5-cd440b8ff39e

### 1:5: PASS

- The verse (4 words, simple script, from the stored Quran):
  > اياك نعبد واياك نستعين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 48
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 48
  - On Qaf: https://qaf.ai/passages/602a62a0-2c27-5677-abd4-311d09f0c3b2
  - The printed page: https://app.turath.io/book/23604?print_page=1%2C48
- First 200 characters of the passage (1,507 characters in all):
  > # [سورة الفاتحة (١): آية ٥] ﴿إِيّاكَ نَعْبُدُ وَإِيّاكَ نَسْتَعِينُ ۝٥﴾ قرأ السبعة والجمهور بتشديد الياء من إياك وقرأ عمرو بن فائد بتخفيفها مع كسر الهمزة وهي قراءة شاذة مردودة لأن إيا: ضوء الشمس (٢)، 
- Found in the passage: 11 of the verse's 11 consonants (100%), the longest unbroken stretch 11, starting at character 36.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 205 (printing 1503): quotes the verse. https://qaf.ai/passages/a2e04c16-f49a-5f9e-96a4-bc5351f6911a
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 134 (printing 8473): quotes the verse. https://qaf.ai/passages/f619a32f-6b1f-5c94-90fa-87144297ddb0
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 215 (printing 1509): quotes the verse. https://qaf.ai/passages/92be2791-9d8e-56b7-9c15-6bce3f6de8d3
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 135 (printing 8473): quotes the verse. https://qaf.ai/passages/2dcee238-fbcf-5e67-ab88-e24dc32b075f

### 2:2: PASS

- The verse (7 words, simple script, from the stored Quran):
  > ذلك الكتاب لا ريب فيه هدى للمتقين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 161
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 161
  - On Qaf: https://qaf.ai/passages/3e15bd98-b9f2-5c01-89fa-d8f2e4d4efba
  - The printed page: https://app.turath.io/book/8473?print_page=1%2C161
- First 200 characters of the passage (1,099 characters in all):
  > فقالوا: لقد تشابه علينا أمره، فيزعمون أن هؤلاء الآيات نزلت فيهم: ﴿هُوَ الَّذِي أَنْزَلَ عَلَيْكَ الْكِتَابَ مِنْهُ آيَاتٌ مُحْكَمَاتٌ هُنَّ أُمُّ الْكِتَابِ وَأُخَرُ مُتَشَابِهَاتٌ﴾ [آل عمران: ٧] (١٦)
- Found in the passage: 20 of the verse's 20 consonants (100%), the longest unbroken stretch 20, starting at character 438.
- From where the verse is quoted (200 characters):
  > ذَلِكَ الْكِتَابُ لا رَيْبَ فِيهِ هُدًى لِلْمُتَّقِينَ ۝٢﴾ قال ابن جُرَيج: قال ابن عباس:»ذَلِكَ الْكِتَابُ«: هذا الكتاب. وكذا قال مجاهد، وعكرمة، وسعيد بن جبير، والسديّ ومقاتل بن حيان، وزيد بن أسلم، وا
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 72 (printing 23604): quotes the verse. https://qaf.ai/passages/11aa7843-75b5-5de0-98f0-5fbcfbd24ac3
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 258 (printing 1509): quotes the verse. https://qaf.ai/passages/0222c128-c609-5260-8cd5-7a63180f8905
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 250 (printing 1503): quotes the verse. https://qaf.ai/passages/d43992bc-0bd7-5e65-8bb6-77db5a5c1e28
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 73 (printing 23604): does not quote the verse. https://qaf.ai/passages/d6cc5a53-8b16-5407-9081-bb757dcc7a3d

### 2:21: PASS

- The verse (12 words, simple script, from the stored Quran):
  > يا ايها الناس اعبدوا ربكم الذي خلقكم والذين من قبلكم لعلكم تتقون
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 194
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 194
  - On Qaf: https://qaf.ai/passages/7b965f50-db3b-5431-b214-e9cd75e26a1f
  - The printed page: https://app.turath.io/book/8473?print_page=1%2C194
- First 200 characters of the passage (1,620 characters in all):
  > ﴿يَا أَيُّهَا النَّاسُ اعْبُدُوا رَبَّكُمُ الَّذِي خَلَقَكُمْ وَالَّذِينَ مِنْ قَبْلِكُمْ لَعَلَّكُمْ تَتَّقُونَ ۝٢١ الَّذِي جَعَلَ لَكُمُ الأَرْضَ فِرَاشًا وَالسَّمَاءَ بِنَاءً وَأَنْزَلَ مِنَ السَّم
- Found in the passage: 37 of the verse's 37 consonants (100%), the longest unbroken stretch 37, starting at character 11.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 296 (printing 1503): quotes the verse. https://qaf.ai/passages/5d9bada4-ea77-59c5-ba6f-2783b5836b55
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 103 (printing 23604): quotes the verse. https://qaf.ai/passages/7f6a5328-7a1b-5255-b0f9-9a67e3c6c0cb
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 305 (printing 1509): quotes the verse. https://qaf.ai/passages/b5879a18-9b2a-5f07-9012-7c921aa0a2be
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 12, p. 207 (printing 1509): quotes the verse. https://qaf.ai/passages/340147f7-b075-520c-b994-66c4d985da0a

### 2:30: PASS

- The verse (28 words, simple script, from the stored Quran):
  > واذ قال ربك للملائكة اني جاعل في الارض خليفة قالوا اتجعل فيها من يفسد فيها ويسفك الدماء ونحن نسبح بحمدك ونقدس لك قال اني اعلم ما لا تعلمون
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 325
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 325
  - On Qaf: https://qaf.ai/passages/dba5c765-8d4c-5b93-ba1a-2c7cc0b2ef38
  - The printed page: https://app.turath.io/book/1503?print_page=1%2C325
- First 200 characters of the passage (1,247 characters in all):
  > ﴿وَإِذْ قَالَ رَبُّكَ لِلْمَلَائِكَةِ إِنِّي جَاعِلٌ فِي الْأَرْضِ خَلِيفَةً قَالُوا أَتَجْعَلُ فِيهَا مَنْ يُفْسِدُ فِيهَا وَيَسْفِكُ الدِّمَاءَ وَنَحْنُ نُسَبِّحُ بِحَمْدِكَ وَنُقَدِّسُ لَكَ قَالَ إ
- Found in the passage: 76 of the verse's 76 consonants (100%), the longest unbroken stretch 76, starting at character 6.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 123 (printing 23604): quotes the verse. https://qaf.ai/passages/803b9f66-21ed-5b0c-ada3-7a6e3313252d
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 127 (printing 23604): quotes the verse. https://qaf.ai/passages/102423fc-6354-5586-81be-1f304588f6d4
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 329 (printing 1503): quotes the verse. https://qaf.ai/passages/19198b13-e3ee-5b36-8930-59f91916de7d
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 340 (printing 1509): quotes the verse. https://qaf.ai/passages/8beb4804-146a-56cc-9083-88f6dacf1df1

### 2:43: PASS

- The verse (7 words, simple script, from the stored Quran):
  > واقيموا الصلاة واتوا الزكاة واركعوا مع الراكعين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 151
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 151
  - On Qaf: https://qaf.ai/passages/47129100-020e-53f9-aa09-4bf776774779
  - The printed page: https://app.turath.io/book/23604?print_page=1%2C151
- First 200 characters of the passage (1,037 characters in all):
  > ﴿وَأَقِيمُوا الصَّلاةَ وَآتُوا الزَّكاةَ وَارْكَعُوا مَعَ الرّاكِعِينَ﴾ قال مقاتل: قوله تعالى لأهل الكتاب ﴿وَأَقِيمُوا الصَّلاةَ﴾ أمرهم أن يصلوا مع النبي ﷺ ﴿وَآتُوا الزَّكاةَ﴾ أمرهم أن يؤتوا الزكاة أي
- Found in the passage: 21 of the verse's 21 consonants (100%), the longest unbroken stretch 21, starting at character 6.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 150 (printing 23604): quotes the verse. https://qaf.ai/passages/8a05d217-2a78-5e80-b4a4-c1186c9e27d5
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 245 (printing 8473): quotes the verse. https://qaf.ai/passages/5761356b-7050-5424-afbb-c35639f196db
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 370 (printing 1503): quotes the verse. https://qaf.ai/passages/33e07fd3-c28c-5cff-8115-dc62ca0b7507
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 379 (printing 1509): quotes the verse. https://qaf.ai/passages/b0618fb5-07e4-558e-9ecb-ecb00ffb7fe5

### 2:153: PASS

- The verse (11 words, simple script, from the stored Quran):
  > يا ايها الذين امنوا استعينوا بالصبر والصلاة ان الله مع الصابرين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 336
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 336
  - On Qaf: https://qaf.ai/passages/6db0fa55-fab5-5f45-9581-044723124376
  - The printed page: https://app.turath.io/book/23604?print_page=1%2C336
- First 200 characters of the passage (1,584 characters in all):
  > # [سورة البقرة (٢): الآيات ١٥٣ إلى ١٥٤] ﴿يا أَيُّهَا الَّذِينَ آمَنُوا اِسْتَعِينُوا بِالصَّبْرِ وَالصَّلاةِ إِنَّ اللهَ مَعَ الصّابِرِينَ ۝١٥٣ وَلا تَقُولُوا لِمَنْ يُقْتَلُ فِي سَبِيلِ اللهِ أَمْوات
- Found in the passage: 30 of the verse's 30 consonants (100%), the longest unbroken stretch 30, starting at character 51.
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 126 (printing 1509): quotes the verse. https://qaf.ai/passages/cb986d08-25c1-5f66-85c8-351d8a440963
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 20 (printing 1503): quotes the verse. https://qaf.ai/passages/b176a8cd-c58e-5669-a180-c7ad31416b36
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 465 (printing 8473): quotes the verse. https://qaf.ai/passages/f6e1d4dd-4823-5663-bafc-8549dbbc24ac
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 389 (printing 1509): does not quote the verse. https://qaf.ai/passages/046f1923-afa7-54e6-9971-37cf08c5ec5a

### 2:183: PASS

- The verse (15 words, simple script, from the stored Quran):
  > يا ايها الذين امنوا كتب عليكم الصيام كما كتب على الذين من قبلكم لعلكم تتقون
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 52
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 2، ص 52
  - On Qaf: https://qaf.ai/passages/0824d88f-d4ac-5df9-9d3c-282f1b84d859
  - The printed page: https://app.turath.io/book/1503?print_page=2%2C52
- First 200 characters of the passage (1,248 characters in all):
  > ﴿يَاأَيُّهَا الَّذِينَ آمَنُوا كُتِبَ عَلَيْكُمُ الصِّيَامُ كَمَا كُتِبَ عَلَى الَّذِينَ مِنْ قَبْلِكُمْ لَعَلَّكُمْ تَتَّقُونَ ۝١٨٣ أَيَّامًا مَعْدُودَاتٍ فَمَنْ كَانَ مِنْكُمْ مَرِيضًا أَوْ عَلَى سَ
- Found in the passage: 42 of the verse's 42 consonants (100%), the longest unbroken stretch 42, starting at character 10.
- Decision: the top passage quotes the verse, and the verse after is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 363 (printing 23604): quotes the verse. https://qaf.ai/passages/cde645dc-ecf7-51a1-8d3b-38124df9e76d
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 173 (printing 1509): quotes the verse. https://qaf.ai/passages/5b3585fa-c2c1-506a-87b6-2c714ba95dac
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 497 (printing 8473): quotes the verse. https://qaf.ai/passages/3444aaac-7478-55de-8207-0ff0c430319c
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 497 (printing 8473): quotes the verse. https://qaf.ai/passages/2e0b3b90-72b7-54e0-9807-cc99206ae43f

### 2:255: PASS

- The verse (50 words, simple script, from the stored Quran):
  > الله لا اله الا هو الحي القيوم لا تاخذه سنة ولا نوم له ما في السماوات وما في الارض من ذا الذي يشفع عنده الا باذنه يعلم ما بين ايديهم وما خلفهم ولا يحيطون بشيء من علمه الا بما شاء وسع كرسيه السماوات والارض ولا يئوده حفظهما وهو العلي العظيم
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 429
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 2، ص 429
  - On Qaf: https://qaf.ai/passages/0c87aeb9-47a4-5b30-9fce-509b74c65bd7
  - The printed page: https://app.turath.io/book/1509?print_page=2%2C429
- First 200 characters of the passage (1,245 characters in all):
  > يأمر تعالى [عباد] [¬١] بالإنفاق مما رزقهم في سبيله -سبيل الخير- ليدخروا ثواب ذلك عند ربهم ومليكهم، وليبادروا إلى ذلك في هذه الحياة الدنيا ﴿مِنْ قَبْلِ أَنْ يَأْتِيَ يَوْمٌ﴾ يعني: يوم القيامة ﴿لَا بَيع
- Found in the passage: 114 of the verse's 114 consonants (100%), the longest unbroken stretch 114, starting at character 766.
- From where the verse is quoted (200 characters):
  > اللَّهُ لَا إِلَهَ إلا هُوَ الْحَيُّ الْقَيُّومُ لَا تَأْخُذُهُ سِنَةٌ وَلَا نَوْمٌ لَهُ مَا فِي السَّمَاوَاتِ وَمَا فِي الْأَرْضِ مَنْ ذَا الَّذِي يَشْفَعُ عِنْدَهُ إلا بِإِذْنِهِ يَعْلَمُ مَا بَينَ 
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 671 (printing 8473): quotes the verse. https://qaf.ai/passages/4f2b4522-58db-5264-b0f6-ca8266905896
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 512 (printing 23604): quotes the verse. https://qaf.ai/passages/f198696e-fd9f-534a-ad74-607dbb1caa6d
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 239 (printing 1503): quotes the verse. https://qaf.ai/passages/656a00d2-e823-52e2-8cb6-d6e0656013f6
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 4, p. 388 (printing 1503): quotes the verse. https://qaf.ai/passages/be1f3902-311f-5135-a536-ed4a5b8f7dd9

### 2:286: PASS

- The verse (49 words, simple script, from the stored Quran):
  > لا يكلف الله نفسا الا وسعها لها ما كسبت وعليها ما اكتسبت ربنا لا تؤاخذنا ان نسينا او اخطانا ربنا ولا تحمل علينا اصرا كما حملته على الذين من قبلنا ربنا ولا تحملنا ما لا طاقة لنا به واعف عنا واغفر لنا وارحمنا انت مولانا فانصرنا على القوم الكافرين
- Top passage: Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 569
  - In Arabic: تفسير ابن كثير — ابن كثير، ج 1، ص 569
  - On Qaf: https://qaf.ai/passages/b653c002-6f9a-5975-ad2c-f1fd62cb51ba
  - The printed page: https://app.turath.io/book/23604?print_page=1%2C569
- First 200 characters of the passage (664 characters in all):
  > # [سورة البقرة (٢): الآيات ٢٨٥ إلى ٢٨٦] ﴿آمَنَ الرَّسُولُ بِما أُنْزِلَ إِلَيْهِ مِنْ رَبِّهِ وَالْمُؤْمِنُونَ كُلٌّ آمَنَ بِاللهِ وَمَلائِكَتِهِ وَكُتُبِهِ وَرُسُلِهِ لا نُفَرِّقُ بَيْنَ أَحَدٍ مِنْ 
- Found in the passage: 127 of the verse's 127 consonants (100%), the longest unbroken stretch 127, starting at character 286.
- From where the verse is quoted (200 characters):
  > لا يُكَلِّفُ اللهُ نَفْسًا إِلاّ وُسْعَها لَها ما كَسَبَتْ وَعَلَيْها مَا اِكْتَسَبَتْ رَبَّنا لا تُؤاخِذْنا إِنْ نَسِينا أَوْ أَخْطَأْنا رَبَّنا وَلا تَحْمِلْ عَلَيْنا إِصْرًا كَما حَمَلْتَهُ عَلَى ا
- Decision: the top passage quotes the verse, and the verse before is quoted around it.
- The other results:
  2. Tafsir Ibn Kathir — Ibn Kathir, vol. 1, p. 565 (printing 23604): quotes the verse. https://qaf.ai/passages/2f34327d-f417-5cf1-ba3e-0a01b10b0b82
  3. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 514 (printing 1509): quotes the verse. https://qaf.ai/passages/c872cf1d-54e2-51fb-9a28-bd7cf8626d19
  4. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 299 (printing 1503): quotes the verse. https://qaf.ai/passages/f1d2bee1-3dc2-5c9b-999b-d99093751bae
  5. Tafsir Ibn Kathir — Ibn Kathir, vol. 2, p. 514 (printing 1509): quotes the verse. https://qaf.ai/passages/0193ffaa-8282-5d6d-9442-71ef7b0a7ec0
