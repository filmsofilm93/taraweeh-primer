"""Wording shared by every page, in English, Urdu and Arabic.

The ``nav_`` keys are the back and home buttons at the start of every reader
page's top row (Qasim, 13 Dec 2026: "add back buttons and a home button to
return to the menu").
"""

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "app_name": "Layali",
        "tagline": "Your companion for every night of taraweeh",
        "nav_label": "Back and home",
        "nav_home": "Home",
        "nav_back_to": "Back to {place}",
        "nav_back": "Back",
    },
    "ur": {
        "app_name": "لیالی",
        "tagline": "تراویح کی ہر رات میں آپ کا ساتھی",
        "nav_label": "واپسی اور مرکزی صفحہ",
        "nav_home": "مرکزی صفحہ",
        "nav_back_to": "{place} پر واپس",
        "nav_back": "واپس",
    },
    "ar": {
        "app_name": "ليالي",
        "tagline": "رفيقك في كل ليلة من ليالي التراويح",
        "nav_label": "الرجوع والرئيسية",
        "nav_home": "الرئيسية",
        "nav_back_to": "رجوع إلى {place}",
        "nav_back": "رجوع",
    },
}
