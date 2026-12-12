"""Interface strings for the share picture (``app/share_picture.py``), in English, Arabic and Urdu.

The picture of a night for WhatsApp: the night, its range by surah name and
verse number, and tonight's line. Never the verse's own text (Qasim, 12 Dec
2026). Interface wording only.

A count that can be 2 has a ``_two`` line beside ``_one`` and ``_many``.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # The button under the Share button on the Share card, tonight and on another night.
        "share_picture_button": "Share as a picture",
        "share_picture_button_past": "Share this night as a picture",
        # Said in the card's status line while the picture is fetched, and after.
        "share_picture_making": "Getting the picture ready",
        "share_picture_shared": "Picture shared",
        "share_picture_saved": "Picture saved to your downloads",
        "share_picture_failed": "The picture could not be loaded. Please try again in a minute.",
        # In small type under tonight's line on the picture itself.
        "share_picture_ai": "Written with AI",
    },
    "ar": {
        "share_picture_button": "شارك الليلة صورة",
        "share_picture_button_past": "شارك هذه الليلة صورة",
        "share_picture_making": "نجهز الصورة",
        "share_picture_shared": "تمت مشاركة الصورة",
        "share_picture_saved": "حفظت الصورة في التنزيلات",
        "share_picture_failed": "تعذر تحميل الصورة. حاول مرة أخرى بعد دقيقة.",
        "share_picture_ai": "كتب بالذكاء الاصطناعي",
    },
    "ur": {
        "share_picture_button": "تصویر کے طور پر شیئر کریں",
        "share_picture_button_past": "یہ رات تصویر کے طور پر شیئر کریں",
        "share_picture_making": "تصویر تیار ہو رہی ہے",
        "share_picture_shared": "تصویر شیئر ہو گئی",
        "share_picture_saved": "تصویر ڈاؤن لوڈز میں محفوظ ہو گئی",
        "share_picture_failed": "تصویر لوڈ نہیں ہو سکی۔ ایک منٹ بعد دوبارہ کوشش کریں۔",
        "share_picture_ai": "اے آئی سے لکھا گیا",
    },
}
