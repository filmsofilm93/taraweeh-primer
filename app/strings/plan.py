"""Interface strings for the plan pages, in English, Arabic and Urdu. Interface wording only.

The pages: a mosque's month (``/m/<slug>/plan``) and a plan of one's own
(``/plan``), both built by ``app/plan.py``. Each language has the same keys in
the same order. A quarter is a quarter of a hizb (Urdu "ربع", Arabic "ربع
الحزب"), an eighth of a juz; ``{juz}`` is a share such as 1, 1/2 or 1 1/8.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # Titles
        "plan_title": "Ramadan plan",
        "plan_title_own": "Your Ramadan plan",
        "plan_nights_heading": "The nights",
        # The pace: a preset of nights.py, named in the page's language
        "plan_pace": "Pace: {pace}",
        "plan_pace_juz": "One juz a night",
        "plan_pace_finish27": "Finish on the 27th",
        "plan_pace_finish29": "Finish on the 29th",
        "plan_pace_nights": "{n} nights",
        "plan_khatm": "Khatm: {night}",
        "plan_khatm_date": "Khatm: {night}, {date}",
        "plan_starts": "Taraweeh starts on {date}.",
        "plan_follow": (
            "When the imam stops somewhere else, the mosque's lead moves that night's end. "
            "The nights after it follow on from there, each keeping its own size."
        ),
        "plan_lead_edit": "Change tonight's range or the plan",
        "plan_jump_tonight": "Go to tonight ({night})",
        # A night's row
        "plan_state_past": "Recited",
        "plan_state_tonight": "Tonight",
        "plan_state_planned": "Planned",
        "plan_changed": "Changed",
        "plan_khatm_tag": "Khatm",
        "plan_link_primer": "Read the primer",
        "plan_link_words": "Learn the words",
        "plan_link_listen": "Listen",
        "plan_size_one": "1 quarter (1/8 juz)",
        "plan_size_two": "2 quarters (1/4 juz)",
        "plan_size_many": "{n} quarters ({juz} juz)",
        "plan_size_small": "Less than half a quarter",
        "plan_size_note": "A quarter here is a quarter of a hizb: an eighth of a juz.",
        "plan_own_link": "Following on your own? Make a plan of your own.",
        # A plan of one's own
        "plan_own_intro": (
            "The Quran across the taraweeh nights, at the pace you choose. Nothing is kept on "
            "the server: the whole plan is in this page's address, so you can bookmark it or share it."
        ),
        "plan_own_pace_legend": "When do you want to finish?",
        "plan_own_pace_juz": "Finish on the 30th (one juz a night)",
        "plan_own_start": "First night (if you want dates)",
        "plan_own_start_hint": "The evening of the first taraweeh.",
        "plan_own_show": "Show my plan",
        "plan_own_change": "Change the pace or the date",
        "plan_own_saved": "Open my plan",
        "plan_own_saved_note": "The last plan opened on this phone.",
        "plan_own_follow": (
            "If your imam stops somewhere else, open that night and say where. The nights after it "
            "start one ayah later and keep their own size. One night can cover at most {limit} quarters."
        ),
        "plan_own_stop": "I stopped somewhere else",
        "plan_own_stop_intro": "Where did this night end?",
        "plan_own_surah": "Surah",
        "plan_own_ayah": "Ayah",
        "plan_own_stop_go": "Move the end here",
        "plan_own_stopped": "You stopped at {verse}.",
        "plan_own_stopped_plan": "You stopped at {verse}. The plan said {plan}.",
        "plan_own_undo": "Undo",
        "plan_own_keep": "To keep this plan, bookmark this page or share its address.",
        "plan_own_again": "Start again",
        # What could not be used
        "plan_err_pace": "That pace is not one this page knows. Choose one below.",
        "plan_err_date": "That first night could not be read as a date, so the nights are shown without dates.",
        "plan_err_stop_unread": (
            "A stop could not be read: “{stop}”. A stop is a night, a surah and an ayah, such as 7:5:50."
        ),
        "plan_err_stop_no_night": "Night {n} is not in this plan, so its stop was not used.",
        "plan_err_stop_invalid": "Night {n}: {verse} is not a verse of the Quran.",
        "plan_err_stop_before": "Night {n} starts at {start}, so it cannot end at {verse}.",
        "plan_err_stop_too_long": (
            "Night {n} cannot end at {verse}: one night can cover at most {limit} quarters, "
            "so from {start} it can run to {most} at the furthest."
        ),
        "plan_err_stops_marked": "Some stops could not be used. Each is explained at its night below.",
        "plan_err_too_many": "Only the first {n} stops were used.",
    },
    "ur": {
        # Titles
        "plan_title": "رمضان کا منصوبہ",
        "plan_title_own": "آپ کا رمضان کا منصوبہ",
        "plan_nights_heading": "راتیں",
        # The pace
        "plan_pace": "رفتار: {pace}",
        "plan_pace_juz": "ہر رات ایک پارہ",
        "plan_pace_finish27": "27ویں رات کو ختم",
        "plan_pace_finish29": "29ویں رات کو ختم",
        "plan_pace_nights": "{n} راتیں",
        "plan_khatm": "ختم کی رات: {night}",
        "plan_khatm_date": "ختم کی رات: {night}، {date}",
        "plan_starts": "تراویح {date} کو شروع ہوں گی۔",
        "plan_follow": (
            "اگر امام کسی اور جگہ رک جائیں تو مسجد کے منتظم اس رات کا اختتام بدل دیتے ہیں۔ "
            "اس کے بعد کی راتیں وہیں سے آگے چلتی ہیں، اور ہر رات کی مقدار وہی رہتی ہے۔"
        ),
        "plan_lead_edit": "آج رات کی آیات یا منصوبہ بدلیں",
        "plan_jump_tonight": "آج کی رات پر جائیں ({night})",
        # A night's row
        "plan_state_past": "پڑھی جا چکی",
        "plan_state_tonight": "آج رات",
        "plan_state_planned": "آنے والی",
        "plan_changed": "تبدیل شدہ",
        "plan_khatm_tag": "ختم",
        "plan_link_primer": "پرائمر پڑھیں",
        "plan_link_words": "الفاظ سیکھیں",
        "plan_link_listen": "سنیں",
        "plan_size_one": "1 ربع (1/8 پارہ)",
        "plan_size_two": "2 ربع (1/4 پارہ)",
        "plan_size_many": "{n} ربع ({juz} پارہ)",
        "plan_size_small": "آدھے ربع سے کم",
        "plan_size_note": "یہاں ربع سے مراد حزب کا چوتھائی ہے، یعنی پارے کا آٹھواں حصہ۔",
        "plan_own_link": "اکیلے ساتھ چل رہے ہیں؟ اپنا منصوبہ بنائیں۔",
        # A plan of one's own
        "plan_own_intro": (
            "تراویح کی راتوں میں پورا قرآن، آپ کی چنی ہوئی رفتار سے۔ سرور پر کچھ محفوظ نہیں ہوتا: "
            "پورا منصوبہ اسی صفحے کے پتے میں ہے، اس لیے آپ اسے بک مارک یا شیئر کر سکتے ہیں۔"
        ),
        "plan_own_pace_legend": "آپ کب ختم کرنا چاہتے ہیں؟",
        "plan_own_pace_juz": "30ویں رات کو ختم (ہر رات ایک پارہ)",
        "plan_own_start": "پہلی رات (اگر تاریخیں چاہییں)",
        "plan_own_start_hint": "پہلی تراویح کی شام۔",
        "plan_own_show": "میرا منصوبہ دکھائیں",
        "plan_own_change": "رفتار یا تاریخ بدلیں",
        "plan_own_saved": "میرا منصوبہ کھولیں",
        "plan_own_saved_note": "اس فون پر آخری بار کھولا گیا منصوبہ۔",
        "plan_own_follow": (
            "اگر آپ کے امام کسی اور جگہ رک جائیں تو وہ رات کھولیں اور بتائیں کہ کہاں۔ اس کے بعد کی راتیں "
            "اگلی آیت سے شروع ہوں گی اور ان کی مقدار وہی رہے گی۔ ایک رات میں زیادہ سے زیادہ {limit} ربع ہو سکتے ہیں۔"
        ),
        "plan_own_stop": "تلاوت کسی اور جگہ رکی",
        "plan_own_stop_intro": "یہ رات کہاں ختم ہوئی؟",
        "plan_own_surah": "سورہ",
        "plan_own_ayah": "آیت",
        "plan_own_stop_go": "اختتام یہاں کریں",
        "plan_own_stopped": "تلاوت {verse} پر رکی۔",
        "plan_own_stopped_plan": "تلاوت {verse} پر رکی۔ منصوبے میں {plan} تھا۔",
        "plan_own_undo": "واپس لیں",
        "plan_own_keep": "یہ منصوبہ رکھنے کے لیے یہ صفحہ بک مارک کریں یا اس کا پتہ شیئر کریں۔",
        "plan_own_again": "نئے سرے سے شروع کریں",
        # What could not be used
        "plan_err_pace": "یہ رفتار اس صفحے کو معلوم نہیں۔ نیچے سے ایک چنیں۔",
        "plan_err_date": "پہلی رات کی تاریخ پڑھی نہ جا سکی، اس لیے راتیں تاریخوں کے بغیر دکھائی گئی ہیں۔",
        "plan_err_stop_unread": (
            "رکنے کی ایک جگہ پڑھی نہ جا سکی: «{stop}»۔ رکنے کی جگہ رات، سورہ اور آیت سے لکھی جاتی ہے، جیسے 7:5:50۔"
        ),
        "plan_err_stop_no_night": "رات {n} اس منصوبے میں نہیں، اس لیے اس کی رکنے کی جگہ استعمال نہیں ہوئی۔",
        "plan_err_stop_invalid": "رات {n}: {verse} قرآن کی کوئی آیت نہیں۔",
        "plan_err_stop_before": "رات {n} {start} سے شروع ہوتی ہے، اس لیے {verse} پر ختم نہیں ہو سکتی۔",
        "plan_err_stop_too_long": (
            "رات {n} {verse} پر ختم نہیں ہو سکتی: ایک رات میں زیادہ سے زیادہ {limit} ربع ہو سکتے ہیں، "
            "اس لیے {start} سے یہ زیادہ سے زیادہ {most} تک جا سکتی ہے۔"
        ),
        "plan_err_stops_marked": "رکنے کی کچھ جگہیں استعمال نہ ہو سکیں۔ ہر ایک کی وجہ نیچے اس کی رات میں لکھی ہے۔",
        "plan_err_too_many": "رکنے کی صرف پہلی {n} جگہیں استعمال ہوئیں۔",
    },
    # Arabic: the same lines, in the English order. A count that may pass 10
    # stands apart from its noun ("أرباع الحزب: {n}").
    "ar": {
        # Titles
        "plan_title": "خطة رمضان",
        "plan_title_own": "خطتك في رمضان",
        "plan_nights_heading": "الليالي",
        # The pace
        "plan_pace": "وتيرة الختم: {pace}",
        "plan_pace_juz": "جزء كل ليلة",
        "plan_pace_finish27": "الختم في الليلة السابعة والعشرين",
        "plan_pace_finish29": "الختم في الليلة التاسعة والعشرين",
        "plan_pace_nights": "عدد الليالي: {n}",
        "plan_khatm": "ليلة الختم: {night}",
        "plan_khatm_date": "ليلة الختم: {night}، {date}",
        "plan_starts": "تبدأ التراويح يوم {date}.",
        "plan_follow": (
            "إذا توقف الإمام في موضع آخر نقل مسؤول المسجد نهاية تلك الليلة، "
            "ثم تمضي الليالي التي بعدها من هناك، وتحتفظ كل ليلة بمقدارها."
        ),
        "plan_lead_edit": "تعديل مقدار الليلة أو الخطة",
        "plan_jump_tonight": "اذهب إلى الليلة ({night})",
        # A night's row
        "plan_state_past": "تمت تلاوتها",
        "plan_state_tonight": "الليلة",
        "plan_state_planned": "قادمة",
        "plan_changed": "معدلة",
        "plan_khatm_tag": "الختم",
        "plan_link_primer": "اقرأ الموجز",
        "plan_link_words": "تعلم الكلمات",
        "plan_link_listen": "استمع",
        "plan_size_one": "ربع حزب واحد (1/8 جزء)",
        "plan_size_two": "ربعا حزب (1/4 جزء)",
        "plan_size_many": "أرباع الحزب: {n} ({juz} جزء)",
        "plan_size_small": "أقل من نصف ربع حزب",
        "plan_size_note": "الربع هنا ربع الحزب، أي ثمن الجزء.",
        "plan_own_link": "تتابع وحدك؟ اصنع خطة خاصة بك.",
        # A plan of one's own
        "plan_own_intro": (
            "القرآن موزعا على ليالي التراويح بالوتيرة التي تختارها. لا يحفظ شيء على الخادم: "
            "الخطة كلها في عنوان هذه الصفحة، فيمكنك حفظه في المفضلة أو مشاركته."
        ),
        "plan_own_pace_legend": "متى تريد أن تختم؟",
        "plan_own_pace_juz": "الختم في الليلة الثلاثين (جزء كل ليلة)",
        "plan_own_start": "الليلة الأولى (إن أردت التواريخ)",
        "plan_own_start_hint": "مساء أول ليلة من التراويح.",
        "plan_own_show": "اعرض خطتي",
        "plan_own_change": "تغيير الوتيرة أو التاريخ",
        "plan_own_saved": "افتح خطتي",
        "plan_own_saved_note": "آخر خطة فتحت على هذا الهاتف.",
        "plan_own_follow": (
            "إذا توقف إمامك في موضع آخر فافتح تلك الليلة واذكر أين توقف. تبدأ الليالي التي بعدها "
            "من الآية التالية وتحتفظ كل ليلة بمقدارها. أقصى ما تبلغه الليلة الواحدة من الأرباع: {limit}."
        ),
        "plan_own_stop": "توقفت في موضع آخر",
        "plan_own_stop_intro": "أين انتهت هذه الليلة؟",
        "plan_own_surah": "السورة",
        "plan_own_ayah": "الآية",
        "plan_own_stop_go": "اجعل النهاية هنا",
        "plan_own_stopped": "توقفت عند {verse}.",
        "plan_own_stopped_plan": "توقفت عند {verse}. وكانت الخطة إلى {plan}.",
        "plan_own_undo": "تراجع",
        "plan_own_keep": "لتحتفظ بهذه الخطة احفظ هذه الصفحة في المفضلة أو شارك عنوانها.",
        "plan_own_again": "ابدأ من جديد",
        # What could not be used
        "plan_err_pace": "هذه الوتيرة غير معروفة لهذه الصفحة. اختر واحدة أدناه.",
        "plan_err_date": "تعذرت قراءة تاريخ الليلة الأولى، فعرضت الليالي بلا تواريخ.",
        "plan_err_stop_unread": (
            "تعذرت قراءة موضع توقف: «{stop}». يكتب موضع التوقف برقم الليلة ثم السورة ثم الآية، مثل 7:5:50."
        ),
        "plan_err_stop_no_night": "الليلة {n} ليست في هذه الخطة، فلم يستعمل موضع توقفها.",
        "plan_err_stop_invalid": "الليلة {n}: {verse} ليست آية من القرآن.",
        "plan_err_stop_before": "تبدأ الليلة {n} عند {start}، فلا يمكن أن تنتهي عند {verse}.",
        "plan_err_stop_too_long": (
            "لا يمكن أن تنتهي الليلة {n} عند {verse}: أقصى ما تبلغه الليلة الواحدة من الأرباع: {limit}، "
            "فأبعد ما تصل إليه من {start} هو {most}."
        ),
        "plan_err_stops_marked": "تعذر استعمال بعض مواضع التوقف، وتجد سبب كل منها عند ليلته أدناه.",
        "plan_err_too_many": "استعملت مواضع التوقف الأولى فقط، وعددها: {n}.",
    },
}
