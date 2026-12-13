"""Interface strings for the Credits page (``app/routes/credits.py``), in English, Arabic and Urdu.

Qasim, 13 Dec 2026: "put all the licenses and credits into one separate tab that
people can click somewhere in a menu, i don't want it to continuously show up
again and again". So every source, credit and licence line lives on this one
page, reached from the language menu on every reader page and from the foot of
the lead's pages.

Interface wording only. Every name (a source, a book, a person, a font, a
licence) is passed in as a placeholder and shown in Latin letters as its owner
writes it, so the Arabic lines hold Arabic letters only. Copyright notices are
data, kept verbatim in ``app/routes/credits.py`` and never translated.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "credits_title": "Credits",
        "credits_back": "Back",
        "credits_intro": "Where everything in Layali comes from.",
        "credits_quran_heading": "The Quran",
        "credits_quran_text": "The Quran's text is from {qul}, in two scripts: {uthmani} ({hafs}) and {indopak} ({khatt}).",
        "credits_quran_api": "The verse recordings, and each word's script, transliteration, timing and Urdu meaning, are from {qf}.",
        "credits_translations_heading": "Translations",
        "credits_translation_en": "English: {name}, from {qul}.",
        "credits_translation_ur": "Urdu: {name}, from {qul}.",
        "credits_recordings_heading": "Recordings",
        "credits_reciter": "Recitation: {name}.",
        "credits_word_sounds": "Word recordings: {source}.",
        "credits_words_heading": "Words",
        "credits_word_meanings": "Word meanings: English word by word from {qul}, and Urdu from {qf}.",
        "credits_corpus": "Roots, dictionary forms and joined pieces: the {name} ({link}).",
        "credits_tanzil": "The corpus builds on the {name} ({link}).",
        "credits_books_heading": "Books",
        "credits_books": "The book quotes are copied from these books, found through {qaf}:",
        "credits_recite_heading": "Recite",
        "credits_tilawa": "Recite listens with {tilawa} ({link}). Its engine is shared under the {mit} licence and its models under {ccby}.",
        "credits_day_heading": "Prayer times",
        "credits_adhan": "Light mode works out the prayer times on your phone with {adhan} ({link}), shared under the {mit} licence.",
        "credits_geonames": "A mosque's city is found with place data from {geonames} ({link}), shared under {ccby}.",
        "credits_fonts_heading": "Fonts",
        "credits_font_own_licence": "Its licence",
        "credits_font_unchanged": "{licence} allows no change, so this font is served exactly as received.",
        "credits_full_notice": "The full notice",
    },
    "ar": {
        "credits_title": "المصادر",
        "credits_back": "رجوع",
        "credits_intro": "من أين يأتي كل ما في ليالي.",
        "credits_quran_heading": "القرآن الكريم",
        "credits_quran_text": "نص القرآن من {qul}، بخطين: {uthmani} ({hafs}) و{indopak} ({khatt}).",
        "credits_quran_api": "تسجيلات الآيات، ورسم كل كلمة ونطقها بالحروف اللاتينية وتوقيتها ومعناها بالأردية، من {qf}.",
        "credits_translations_heading": "الترجمات",
        "credits_translation_en": "الإنجليزية: {name}، من {qul}.",
        "credits_translation_ur": "الأردية: {name}، من {qul}.",
        "credits_recordings_heading": "التسجيلات",
        "credits_reciter": "التلاوة: {name}.",
        "credits_word_sounds": "تسجيلات الكلمات: {source}.",
        "credits_words_heading": "الكلمات",
        "credits_word_meanings": "معاني الكلمات: الإنجليزية كلمة كلمة من {qul}، والأردية من {qf}.",
        "credits_corpus": "الجذور وصيغ المعجم والحروف المتصلة: {name} ({link}).",
        "credits_tanzil": "ويقوم هذا المعجم على {name} ({link}).",
        "credits_books_heading": "الكتب",
        "credits_books": "النقول من الكتب منسوخة من هذه الكتب، وقد وجدت عبر {qaf}:",
        "credits_recite_heading": "اتل",
        "credits_tilawa": "تستمع صفحة «اتل» عبر {tilawa} ({link}). ومحركه منشور بترخيص {mit}، ونماذجه بترخيص {ccby}.",
        "credits_day_heading": "مواقيت الصلاة",
        "credits_adhan": "يحسب الوضع الفاتح مواقيت الصلاة على هاتفك بمكتبة {adhan} ({link})، المنشورة بترخيص {mit}.",
        "credits_geonames": "يعرف موقع مدينة المسجد من بيانات أماكن {geonames} ({link})، المنشورة بترخيص {ccby}.",
        "credits_fonts_heading": "الخطوط",
        "credits_font_own_licence": "ترخيصه",
        "credits_font_unchanged": "{licence} لا يسمح بأي تغيير، لذا يقدم هذا الخط كما وصل تماما.",
        "credits_full_notice": "نص الإشعار كاملا",
    },
    "ur": {
        "credits_title": "ماخذ",
        "credits_back": "واپس",
        "credits_intro": "لیالی میں سب کچھ کہاں سے آتا ہے۔",
        "credits_quran_heading": "قرآن مجید",
        "credits_quran_text": "قرآن کا متن {qul} سے ہے، دو رسم الخط میں: {uthmani} ({hafs}) اور {indopak} ({khatt})۔",
        "credits_quran_api": "آیات کی ریکارڈنگ، اور ہر لفظ کا رسم الخط، لاطینی حروف میں تلفظ، وقت اور اردو معنی، {qf} سے ہیں۔",
        "credits_translations_heading": "تراجم",
        "credits_translation_en": "انگریزی: {name}، {qul} سے۔",
        "credits_translation_ur": "اردو: {name}، {qul} سے۔",
        "credits_recordings_heading": "ریکارڈنگ",
        "credits_reciter": "تلاوت: {name}۔",
        "credits_word_sounds": "الفاظ کی ریکارڈنگ: {source}۔",
        "credits_words_heading": "الفاظ",
        "credits_word_meanings": "الفاظ کے معنی: انگریزی لفظ بہ لفظ {qul} سے، اور اردو {qf} سے۔",
        "credits_corpus": "مادے، لغت کی شکلیں اور جڑنے والے حروف: {name} ({link})۔",
        "credits_tanzil": "یہ کارپس {name} ({link}) پر مبنی ہے۔",
        "credits_books_heading": "کتابیں",
        "credits_books": "کتابوں کے اقتباسات ان کتابوں سے نقل کیے گئے ہیں، جو {qaf} کے ذریعے ملیں:",
        "credits_recite_heading": "تلاوت",
        "credits_tilawa": "تلاوت کا صفحہ {tilawa} ({link}) کے ذریعے سنتا ہے۔ اس کا انجن {mit} لائسنس کے تحت اور اس کے ماڈل {ccby} کے تحت دستیاب ہیں۔",
        "credits_day_heading": "نماز کے اوقات",
        "credits_adhan": "روشن انداز نماز کے اوقات آپ کے فون پر {adhan} ({link}) سے نکالتا ہے، جو {mit} لائسنس کے تحت دستیاب ہے۔",
        "credits_geonames": "مسجد کا شہر {geonames} ({link}) کے مقامات کے ڈیٹا سے ڈھونڈا جاتا ہے، جو {ccby} کے تحت دستیاب ہے۔",
        "credits_fonts_heading": "فونٹ",
        "credits_font_own_licence": "اس کا لائسنس",
        "credits_font_unchanged": "{licence} کسی تبدیلی کی اجازت نہیں دیتا، اس لیے یہ فونٹ بالکل ویسا ہی دیا جاتا ہے جیسا ملا۔",
        "credits_full_notice": "مکمل نوٹس",
    },
}
