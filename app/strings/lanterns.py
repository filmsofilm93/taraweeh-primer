"""Interface strings for the lanterns (``reader/_lanterns.html``), in English, Arabic and Urdu.

The row of the plan's nights, one lantern each, lit on this device once a reader
has reached the last card of that night. Interface wording only.

A count that can be 2 has a ``_two`` line beside ``_one`` and ``_many``. The
Arabic ``_many`` line keeps the count apart from the noun (": {n}"), as the
reader's own counts do, so no plural has to agree with the number.

``{night}`` is the night's own label ("Night 3", or its Urdu or Arabic ordinal);
``{total}`` is how many nights the mosque's plan has.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "lanterns_title": "Your lanterns",
        "lanterns_read": "{night}, read",
        "lanterns_unread": "{night}, not read yet",
        "lanterns_tonight_read": "{night}, tonight, read",
        "lanterns_tonight_unread": "{night}, tonight, not read yet",
        "lanterns_count_none": "A night lights when you reach its last card.",
        "lanterns_count_one": "1 of {total} nights read.",
        "lanterns_count_two": "2 of {total} nights read.",
        "lanterns_count_many": "{n} of {total} nights read.",
        "lanterns_all": "Every night of the plan is lit.",
        "lanterns_note": "Kept on this device only.",
        "lanterns_no_storage": "This browser cannot keep which nights you have read, so the lanterns stay unlit.",
    },
    "ar": {
        "lanterns_title": "فوانيسك",
        "lanterns_read": "{night}، مقروءة",
        "lanterns_unread": "{night}، لم تقرأ بعد",
        "lanterns_tonight_read": "{night}، وهي الليلة، مقروءة",
        "lanterns_tonight_unread": "{night}، وهي الليلة، لم تقرأ بعد",
        "lanterns_count_none": "تضيء الليلة حين تبلغ بطاقتها الأخيرة.",
        "lanterns_count_one": "قرئت ليلة واحدة من {total}.",
        "lanterns_count_two": "قرئت ليلتان من {total}.",
        "lanterns_count_many": "الليالي المقروءة: {n} من {total}.",
        "lanterns_all": "أضاءت ليالي الخطة كلها.",
        "lanterns_note": "تحفظ على هذا الجهاز وحده.",
        "lanterns_no_storage": "لا يستطيع هذا المتصفح أن يحفظ الليالي التي قرأتها، فتبقى الفوانيس مطفأة.",
    },
    "ur": {
        "lanterns_title": "آپ کی قندیلیں",
        "lanterns_read": "{night}، پڑھی گئی",
        "lanterns_unread": "{night}، ابھی نہیں پڑھی",
        "lanterns_tonight_read": "{night}، آج رات، پڑھی گئی",
        "lanterns_tonight_unread": "{night}، آج رات، ابھی نہیں پڑھی",
        "lanterns_count_none": "آخری کارڈ تک پہنچنے پر رات روشن ہوتی ہے۔",
        "lanterns_count_one": "{total} میں سے 1 رات پڑھی گئی۔",
        "lanterns_count_two": "{total} میں سے 2 راتیں پڑھی گئیں۔",
        "lanterns_count_many": "{total} میں سے {n} راتیں پڑھی گئیں۔",
        "lanterns_all": "پلان کی سب راتیں روشن ہو گئیں۔",
        "lanterns_note": "صرف اسی آلے پر محفوظ۔",
        "lanterns_no_storage": "یہ براؤزر یاد نہیں رکھ سکتا کہ آپ نے کون سی راتیں پڑھیں، اس لیے قندیلیں بجھی رہتی ہیں۔",
    },
}
