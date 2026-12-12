"""Interface strings for the progress page (``app/routes/progress.py``), in English, Arabic and Urdu.

The page an imam puts on a screen: how far the mosque's khatm has come.
Interface wording only.

A count that can be 2 has a ``_two`` line beside ``_one`` and ``_many``.
None here needs one: every count stands apart from its noun (a large number
above "of 114 surahs", or "Nights planned: {n}"), and the noun follows the
total, which is never 2.

"Once tonight is recited" says what the cover's moon says: during the day
tonight's part has not been recited yet, so the large number counts it as
done only "once tonight is recited", and the line under it gives the share
before tonight. Its ``{percent}`` is the number with its sign ("23%"): the
page puts it in a <bdi>, so it reads "23%" on every page, as the large one does.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "progress_title": "Khatm progress",
        "progress_description": "How far the khatm at {mosque} has come.",
        "progress_night_of": "Night {n} of {total}",
        "progress_percent_after": "of the Quran, once tonight is recited",
        "progress_percent_before": "{percent} before tonight",
        "progress_percent_complete": "of the Quran",
        "progress_tonight": "Tonight",
        "progress_counts_heading": "With tonight",
        "progress_counts_heading_complete": "Recited",
        "progress_juz_of": "of {total} juz",
        "progress_surahs_of": "of {total} surahs",
        "progress_verses_of": "of {total} verses",
        "progress_nights": "nights",
        "progress_khatm_due": "Khatm due: night {n}",
        "progress_khatm_due_date": "Khatm due: night {n}, {date}",
        "progress_khatm_tonight": "The khatm is tonight",
        "progress_before_heading": "Taraweeh starts on {date}",
        "progress_before_plan": "Nights planned: {n}",
        "progress_complete_note": "The recitation of the whole Quran is complete.",
        "progress_fullscreen": "Full screen",
        "progress_fullscreen_exit": "Leave full screen",
        "progress_updates": "This page updates itself every 10 minutes.",
        "progress_link": "Show the khatm on a screen",
        "progress_lead_hint": "A page for a TV or projector in the prayer hall. It picks up your changes within ten minutes.",
    },
    "ar": {
        "progress_title": "تقدم الختمة",
        "progress_description": "إلى أين وصلت الختمة في {mosque}.",
        "progress_night_of": "الليلة {n} من {total}",
        "progress_percent_after": "من القرآن بانتهاء تلاوة الليلة",
        "progress_percent_before": "{percent} قبل الليلة",
        "progress_percent_complete": "من القرآن",
        "progress_tonight": "تلاوة الليلة",
        "progress_counts_heading": "مع تلاوة الليلة",
        "progress_counts_heading_complete": "ما تمت تلاوته",
        "progress_juz_of": "من {total} جزءا",
        "progress_surahs_of": "من {total} سورة",
        "progress_verses_of": "من {total} آية",
        "progress_nights": "عدد الليالي",
        "progress_khatm_due": "الختم: الليلة {n}",
        "progress_khatm_due_date": "الختم: الليلة {n}، {date}",
        "progress_khatm_tonight": "الختم الليلة",
        "progress_before_heading": "تبدأ التراويح يوم {date}",
        "progress_before_plan": "عدد الليالي: {n}",
        "progress_complete_note": "اكتملت تلاوة القرآن كله.",
        "progress_fullscreen": "ملء الشاشة",
        "progress_fullscreen_exit": "الخروج من ملء الشاشة",
        "progress_updates": "تتحدث هذه الصفحة تلقائيا كل 10 دقائق.",
        "progress_link": "اعرض الختمة على شاشة",
        "progress_lead_hint": "صفحة لشاشة أو جهاز عرض في المصلى، تظهر فيها تعديلاتك خلال عشر دقائق.",
    },
    "ur": {
        "progress_title": "ختمِ قرآن کی پیش رفت",
        "progress_description": "{mosque} میں ختمِ قرآن کہاں تک پہنچا۔",
        "progress_night_of": "رات {n}، کل {total}",
        "progress_percent_after": "قرآن، آج رات کی تلاوت کے بعد",
        "progress_percent_before": "آج رات سے پہلے {percent}",
        "progress_percent_complete": "قرآن",
        "progress_tonight": "آج رات",
        "progress_counts_heading": "آج رات سمیت",
        "progress_counts_heading_complete": "مکمل تلاوت",
        "progress_juz_of": "{total} پاروں میں سے",
        "progress_surahs_of": "{total} سورتوں میں سے",
        "progress_verses_of": "{total} آیات میں سے",
        "progress_nights": "راتیں",
        "progress_khatm_due": "ختم: رات {n}",
        "progress_khatm_due_date": "ختم: رات {n}، {date}",
        "progress_khatm_tonight": "ختمِ قرآن آج رات",
        "progress_before_heading": "تراویح {date} سے شروع ہوگی",
        "progress_before_plan": "کل راتیں: {n}",
        "progress_complete_note": "پورے قرآن کی تلاوت مکمل ہو گئی۔",
        "progress_fullscreen": "پوری اسکرین",
        "progress_fullscreen_exit": "پوری اسکرین بند کریں",
        "progress_updates": "یہ صفحہ ہر 10 منٹ بعد خود تازہ ہوتا ہے۔",
        "progress_link": "ختمِ قرآن اسکرین پر دکھائیں",
        "progress_lead_hint": "نماز ہال میں ٹی وی یا پروجیکٹر کے لیے ایک صفحہ۔ آپ کی تبدیلیاں دس منٹ کے اندر اس پر آ جاتی ہیں۔",
    },
}
