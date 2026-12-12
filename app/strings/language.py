"""Interface strings for choosing a language, and the few lines an Arabic page needs.

The language menu's own words, and the lines that say how a night was made
on a page that shows each verse alone (no translation beside it) and each
book quote in its own Arabic. The other interface strings are in
``common``, ``reader`` and ``lead``; ``app.i18n`` merges them all.

Interface wording only: no Quran text, translation or book text.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "language_menu": "Language",
        "language_menu_label": "Choose a language",
        # The Quran's script, under the languages in the same menu.
        "script_menu": "Quran script",
        "script_uthmani": "Uthmani",
        "script_indopak": "IndoPak",
        # A page whose verses stand alone, without a translation beside them.
        "reader_how_2_body_alone": "None beside the verses: each verse is shown alone, in Arabic, as published.",
        "reader_print_made_alone": "How this was made: Quran text is shown in Arabic as published, with no translation beside it; book quotes are copied by code from the named books, in their own Arabic; the summary and themes are written by AI in English from the {source} translation, checked by code, then translated by AI.",
        "lead_prep_made_alone": "Quran text is shown in Arabic as published, with no translation beside it. Each passage is copied by code from the named book, in its own Arabic. Theme titles and the one-line notes beside themes and verses are written by AI in English, then translated by AI.",
    },
    "ar": {
        "language_menu": "اللغة",
        "language_menu_label": "اختر اللغة",
        "script_menu": "خط المصحف",
        "script_uthmani": "العثماني",
        "script_indopak": "الهندي",
        "reader_how_2_body_alone": "لا ترجمة بجانب الآيات: تظهر كل آية بنصها العربي وحده، كما صدرت.",
        "reader_print_made_alone": "كيف أعددنا هذا: نص القرآن معروض بالعربية كما صدر، دون ترجمة بجانبه؛ والاقتباسات نقلتها الشيفرة البرمجية من الكتب المسماة بنصها العربي؛ والملخص والموضوعات كتبها الذكاء الاصطناعي بالإنجليزية اعتمادا على ترجمة {source}، وتحققت منها الشيفرة، ثم ترجمها الذكاء الاصطناعي إلى العربية.",
        "lead_prep_made_alone": "نص القرآن معروض بالعربية كما صدر، دون ترجمة بجانبه. وكل مقطع نقلته الشيفرة البرمجية من الكتاب المسمى، بنصه العربي. أما عناوين الموضوعات والتعليقات القصيرة بجانب الموضوعات والآيات فكتبها الذكاء الاصطناعي بالإنجليزية ثم ترجمها إلى العربية.",
    },
    "ur": {
        "language_menu": "زبان",
        "language_menu_label": "زبان منتخب کریں",
        "script_menu": "رسم الخط",
        "script_uthmani": "عثمانی",
        "script_indopak": "انڈو پاک",
        "reader_how_2_body_alone": "آیات کے ساتھ کوئی ترجمہ نہیں: ہر آیت اکیلی، اپنے عربی متن میں، جیسی شائع ہوئی ویسی ہی دکھائی جاتی ہے۔",
        "reader_print_made_alone": "یہ کیسے تیار ہوا: قرآن کا متن عربی میں جیسا شائع ہوا ویسا ہی ہے، ساتھ کوئی ترجمہ نہیں؛ اقتباسات کوڈ نے اصل کتابوں سے ان کی اپنی عربی میں نقل کیے؛ خلاصہ اور موضوعات اے آئی نے {source} ترجمے سے انگریزی میں لکھے، کوڈ نے جانچے، پھر اے آئی نے ترجمہ کیا۔",
        "lead_prep_made_alone": "قرآن کا متن عربی میں جیسا شائع ہوا ویسا ہی ہے، ساتھ کوئی ترجمہ نہیں۔ ہر اقتباس کوڈ نے اصل کتاب سے اس کی اپنی عربی میں نقل کیا ہے۔ موضوعات کے عنوان، اور موضوعات اور آیات کے ساتھ دی گئی ایک سطری وضاحتیں اے آئی نے لکھی ہیں۔",
    },
}
