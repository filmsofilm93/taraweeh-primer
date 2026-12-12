"""Wording of the lead's pages: home, create a mosque, edit, prep sheet, poster.

The lead is a volunteer at a mosque, not a programmer, so every line here is
plain. The pages are in English, with two exceptions: the door poster is
bilingual, and the imam's prep sheet follows the reader's language, so their
lines also exist in Urdu and Arabic. The lines added on 10 Dec 2026 for setting
tonight's range (from and to) exist in Urdu and Arabic as well, ready for the
day the edit page follows the reader's language; today that page is shown in
English.

One line is fixed by the build brief and must keep its meaning: "Passages for
tonight's short talk. Check each against its source before quoting."
"""

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # Shared by the lead's pages
        "lead_skip": "Skip to the page",
        "lead_home_link": "Taraweeh Primer, home",
        "lead_foot_report": "Report a problem",
        "lead_copy": "Copy the link",
        "lead_copied": "Copied",
        # Home
        "lead_home_title": "Tonight's taraweeh in 2 minutes",
        "lead_home_lede": (
            "A two-minute read, in English, Arabic or Urdu, of what your mosque will recite "
            "tonight. Open it on the way in."
        ),
        "lead_home_image_alt": (
            "Taraweeh Primer: a moon inside a ring of thirty segments, one for each night."
        ),
        "lead_home_setup": "Set up your mosque",
        "lead_home_demo": "See tonight at the demo mosque",
        "lead_home_how": "How it works",
        "lead_home_step1_title": "One person sets tonight's range",
        "lead_home_step1": (
            "A volunteer at the mosque says where tonight's recitation ends. "
            "It takes a minute, and there are no accounts."
        ),
        "lead_home_step2_title": "Everyone opens one link",
        "lead_home_step2": (
            "No app and no login. Share the link in the mosque's group chat, "
            "or print the door poster with its QR code."
        ),
        "lead_home_step3_title": "Six short cards",
        "lead_home_step3": (
            "A summary, the themes, verses to listen for and a lesson quoted "
            "from a classical tafsir."
        ),
        "lead_home_trust_title": "Where the words come from",
        "lead_home_trust": (
            "Quran text and its translation are copied word for word from published "
            "sources. Scholars are quoted in their own Arabic, with the book and the "
            "page. AI writes the short summary and the themes and translates the "
            "scholars' words. It never writes Quran text, hadith or tafsir of its own."
        ),
        # Create a mosque
        "lead_new_title": "Set up your mosque",
        "lead_new_intro": (
            "You will get one link to share with everyone, and a PIN that lets you "
            "change tonight's range. It takes about two minutes."
        ),
        "lead_new_closed_title": "Setting up a mosque is closed",
        "lead_new_closed": "New mosques cannot be set up on this site right now.",
        "lead_new_closed_mail": "If you help run a mosque and would like to use it, write to",
        "lead_new_code": "Setup code",
        "lead_new_code_hint": "The code you were given for setting up a mosque.",
        "lead_new_name": "Mosque's name",
        "lead_new_name_hint": "As people know it. It appears on every page and on the poster.",
        "lead_new_city": "City or town (optional)",
        "lead_new_zone": "Time zone",
        "lead_new_zone_hint": (
            "Start typing the nearest big city, for example Edmonton or Karachi, "
            "and pick it from the list. It decides when tonight begins."
        ),
        "lead_new_preset": "How the Quran is divided over the nights",
        "lead_new_preset_hint": (
            "Pick the closest. You can still change where each night ends."
        ),
        "lead_preset_juz": "One juz a night",
        "lead_preset_juz_hint": "A juz every night, for 30 nights.",
        "lead_preset_finish27": "Finish on the 27th",
        "lead_preset_finish27_hint": "A little more than a juz each night. Complete on night 27.",
        "lead_preset_finish29": "Finish on the 29th",
        "lead_preset_finish29_hint": "A little more at the start. Complete on night 29.",
        "lead_new_first": "First night of taraweeh",
        "lead_new_first_hint": (
            "The date of the evening of the first taraweeh. You can change it later."
        ),
        "lead_new_pin": "Choose an edit PIN",
        "lead_new_pin_hint": (
            "{min} digits or more. You will need it every time you change the range. "
            "It is shown once on the next page."
        ),
        "lead_new_submit": "Create the mosque",
        "lead_err_summary": "Please check the marked fields.",
        "lead_err_setup_code": "That setup code is not right.",
        "lead_err_setup_locked": (
            "Too many wrong setup codes from this connection. Try again in {minutes} minutes."
        ),
        "lead_err_setup_locked_one": (
            "Too many wrong setup codes from this connection. Try again in a minute."
        ),
        "lead_err_retype": "For safety, type the setup code and the PIN again.",
        "lead_err_name": "Enter the mosque's name.",
        "lead_err_name_long": "Keep this to {max} letters or fewer.",
        "lead_err_timezone": (
            "Pick a time zone from the list, such as America/Edmonton or Asia/Karachi."
        ),
        "lead_err_preset": "Choose one of the three.",
        "lead_err_date": "Enter the date of the first night.",
        "lead_err_date_far": "That date is too far from today. Check the year.",
        "lead_err_pin_digits": "Use digits only, {min} or more.",
        "lead_err_pin_short": "The PIN needs {min} digits or more.",
        "lead_err_pin_long": "Keep the PIN to {max} digits or fewer.",
        "lead_err_new_cap": (
            "Many mosques were set up today, so this is paused until tomorrow. "
            "Nothing was saved."
        ),
        # Confirmation after creating
        "lead_created_title": "{name} is set up",
        "lead_created_pin": "Your edit PIN",
        "lead_created_pin_note": "Write it down now. It is not shown again.",
        "lead_created_pin_gone": (
            "Your PIN was shown once, when you created the mosque. It is not shown again."
        ),
        "lead_lost_pin_mail": "If you lose the PIN, write to",
        "lead_lost_pin_plain": (
            "If you lose the PIN, write to the person who gave you the setup code."
        ),
        "lead_created_share": "The link for everyone",
        "lead_created_share_note": "Send this to the mosque's group chat. No app, no login.",
        "lead_created_edit": "The link for you",
        "lead_created_edit_note": "It asks for the PIN. Keep it for yourself.",
        "lead_created_next_edit": "Set tonight's range",
        "lead_created_next_poster": "Print the door poster",
        # The PIN form
        "lead_pin_title": "Enter the edit PIN",
        "lead_pin_intro": "Only the person who looks after {name}'s range needs this page.",
        "lead_pin_label": "Edit PIN",
        "lead_pin_submit": "Open the edit page",
        "lead_pin_signed_out": "You are signed out.",
        "lead_pin_reader": "Here to read? Open tonight's page",
        "lead_err_pin_wrong": (
            "That PIN is not right. {left} more tries before a {minutes}-minute wait."
        ),
        "lead_err_pin_wrong_one": (
            "That PIN is not right. One more try before a {minutes}-minute wait."
        ),
        "lead_err_pin_locked": (
            "{tries} wrong PINs in a row. For safety, wait {minutes} minutes and try again."
        ),
        "lead_err_pin_locked_one": (
            "{tries} wrong PINs in a row. For safety, wait a minute and try again."
        ),
        # The edit page
        "lead_edit_title": "Edit {name}",
        "lead_edit_demo": (
            "This is the demo mosque. Try anything: the page shows what would change, "
            "but nothing is saved and no primer is written."
        ),
        "lead_edit_tonight": "Tonight",
        "lead_edit_night": "Night {n}",
        "lead_edit_from": "From",
        "lead_edit_to": "to",
        "lead_edit_ayahs": "{count} ayahs",
        "lead_edit_ayahs_one": "1 ayah",
        # A range's length the way mosques count it. A quarter of a hizb is an
        # eighth of a juz, so {juz} is a number such as 1, 1/2 or 1 1/8.
        "lead_size": "about {quarters} quarters of a hizb ({juz} juz)",
        "lead_size_one": "about 1 quarter of a hizb (1/8 juz)",
        "lead_size_small": "less than half a quarter of a hizb",
        "lead_edit_usual": "This is the plan under “{preset}”.",
        "lead_edit_overridden": "You set this end yourself. The usual end is {usual}.",
        "lead_edit_overridden_range": (
            "You set this range yourself. The plan is {from_key} to {to_key}."
        ),
        "lead_edit_before": (
            "Taraweeh has not started at this mosque. The first night is {date}."
        ),
        "lead_edit_before_first": "Night 1 will cover {from_key} to {to_key}.",
        "lead_edit_before_hint": (
            "From the first night on, you can set where each night ends on this page."
        ),
        "lead_edit_complete": (
            "The Quran is complete at this mosque: night {n} was the last. "
            "There is no range to set."
        ),
        "lead_edit_range_help": (
            "Choose where tonight's recitation starts and where it ends. "
            "Nothing changes until you press Save."
        ),
        "lead_edit_from_legend": "From: where tonight starts",
        "lead_edit_from_hint": (
            "By the plan, tonight starts at {planned}. Change this only if your "
            "mosque starts somewhere else tonight."
        ),
        "lead_edit_end_legend": "To: where tonight ends",
        "lead_edit_surah": "Surah",
        "lead_edit_surah_n": "Surah {n}",
        "lead_edit_ayah": "Ayah",
        "lead_edit_end_hint": (
            "Tonight can end anywhere from its start up to a juz and a half after "
            "it. If you move the start and leave this alone, the end moves with it."
        ),
        # Quick choices beside the pickers, filled in from the quarters file.
        "lead_edit_quick_juz": "Or start at the beginning of a juz",
        "lead_edit_quick_juz_none": "Choose a juz",
        "lead_edit_quick_juz_n": "Juz {n} (starts at {start})",
        "lead_edit_quick_use": "Use",
        "lead_edit_quick_use_juz": "Use this juz",
        "lead_edit_quick_end": "Or choose a length from the start",
        "lead_edit_quick_end_none": "Choose a length",
        "lead_edit_quick_end_quarter": "To the end of the quarter",
        "lead_edit_quick_end_juz": "8 quarters (one juz)",
        "lead_edit_quick_end_most": "12 quarters (the most for one night)",
        "lead_edit_quick_use_end": "Use this length",
        "lead_edit_preview_btn": "See what changes",
        "lead_edit_save_range": "Save tonight's range",
        "lead_edit_reset": "Go back to the plan ({from_key} to {to_key})",
        "lead_edit_cap_hint": (
            "A range nobody has used before needs a new primer, which takes a few "
            "minutes to write. A mosque can ask for {n} of these a day."
        ),
        "lead_err_start_invalid": "Choose a surah and an ayah to start from.",
        "lead_err_end_before": "Tonight would start at {start}, so it cannot end before that.",
        "lead_err_end_too_long": (
            "That is too far for one night. The furthest tonight can end is {max}, "
            "a juz and a half from where it starts."
        ),
        "lead_err_end_no_ayah": "Surah {surah} has {count} ayahs. Choose an ayah from 1 to {count}.",
        "lead_err_end_invalid": "Choose a surah and an ayah.",
        "lead_err_no_tonight": "There is no night to change right now.",
        "lead_err_confirm_last": (
            "Nothing was saved yet. Tick the box below to confirm that tonight is "
            "the last night, then save again."
        ),
        "lead_saved_range": "Saved. Tonight now runs from {start} to {end}.",
        "lead_saved_reset": "Saved. Tonight is back on the plan: {start} to {end}.",
        # Added to either of the two above, but only when the primer was queued.
        "lead_saved_primer": "If this range is new, its primer takes a few minutes to write.",
        "lead_saved_settings": "Saved.",
        "lead_cap_mosque_day": (
            "But this mosque has reached today's limit of {mosque_cap} new primers, "
            "so the primer for this range cannot be written today. Save again tomorrow."
        ),
        "lead_cap_app_day": (
            "But the app has reached today's limit for writing new primers, so the "
            "primer for this range cannot be written today. Save again tomorrow."
        ),
        "lead_cap_qaf_week": (
            "But the app has reached this week's limit for looking things up in the "
            "scholars' books, so a new primer cannot be written yet."
        ),
        "lead_queue_failed": (
            "But the primer could not be put in the queue. Save again in a few minutes."
        ),
        # No Qaf key or no model key on this copy of the app (generation.NotSetUp):
        # after a save or a new mosque, and after "Try again".
        "lead_not_set_up": (
            "This copy of the app cannot write new primers yet, because its service "
            "keys are not set. Nights that are already written can still be read. "
            "When whoever runs the app has added the keys, save once more on the edit "
            "page. Nothing was counted against today's limit."
        ),
        "lead_not_set_up_retry": (
            "Nothing was tried again: this copy of the app cannot write new primers "
            "yet, because its service keys are not set. Nothing was counted against "
            "today's limit. When whoever runs the app has added the keys, press "
            "“Try again” on the night's page once more."
        ),
        # The preview of a change
        "lead_preview_title": "If you save this",
        "lead_preview_title_demo": "What this would do",
        "lead_preview_same": "No night's range would change.",
        "lead_preview_same_range": "That is tonight's range as it stands, so nothing would change.",
        "lead_preview_tonight": "Tonight (night {n}) would cover {from_key} to {to_key}: {ayahs}.",
        "lead_preview_tonight_was": "It is {ayahs} now.",
        # Tonight's would-be range beside the plan.
        "lead_preview_size": "That is {size}.",
        "lead_preview_on_plan": "This is the plan for tonight.",
        "lead_preview_vs_more": (
            "That is {ayahs} more than the plan ({from_key} to {to_key})."
        ),
        "lead_preview_vs_less": (
            "That is {ayahs} fewer than the plan ({from_key} to {to_key})."
        ),
        "lead_preview_vs_same": (
            "That is as many ayahs as the plan ({from_key} to {to_key})."
        ),
        "lead_preview_skipped": (
            "It starts {ayahs} after the plan's start, so {from_key} to {to_key} "
            "would not be in tonight or any later night."
        ),
        "lead_preview_again": (
            "It starts {ayahs} before the plan's start ({plan_from}), so the nights "
            "from tonight on would go over {from_key} to {to_key} as well."
        ),
        "lead_preview_last_tonight": (
            "Tonight would be the last night: this range ends on the last verse of "
            "the Quran. From tomorrow the page would say “Khatm complete”, and there "
            "would be no range left to set."
        ),
        "lead_preview_confirm_last": "Yes, tonight is the last night at this mosque",
        "lead_preview_number": "Tonight would be night {then}. It is night {now} now.",
        "lead_preview_before": "Taraweeh would not have started yet: night 1 would be on {date}.",
        "lead_preview_complete": "The Quran would already be complete.",
        "lead_preview_last": "The Quran would be completed on night {then}.",
        "lead_preview_last_was": "Now it is night {now}.",
        "lead_preview_col_night": "Night",
        "lead_preview_col_now": "Now",
        "lead_preview_col_then": "After",
        "lead_preview_unchanged": "no change",
        "lead_preview_none": "no night",
        "lead_preview_more": "Show {count} more nights",
        "lead_preview_past": "Nights already recited never change.",
        # Mosque settings
        "lead_settings_title": "Mosque settings",
        "lead_settings_occasions": "Show “Why it was revealed”",
        "lead_settings_occasions_hint": (
            "Reports about the occasion on which a verse was revealed, each from a "
            "named classical author. Reports like this vary in strength, so they "
            "stay hidden unless you turn this on."
        ),
        "lead_settings_save": "Save settings",
        # Share and print
        "lead_share_title": "Share and print",
        "lead_share_link": "The link for everyone",
        "lead_share_open": "Open tonight's page",
        "lead_share_poster": "Door poster",
        "lead_share_poster_hint": "One printed page with a QR code to tonight's page.",
        "lead_share_prep": "Imam's prep sheet",
        "lead_share_prep_hint": "Tonight's cited passages on one page, for the short talk.",
        "lead_demo_nights": "Preview a night",
        "lead_demo_nights_hint": "Open any night of the demo.",
        "lead_signout": "Sign out",
        # Problems
        "lead_problem_title": "Something needs another try",
        "lead_problem_csrf": (
            "This form has expired, or it was sent from somewhere else. "
            "Go back, reload the page and try again. Nothing was changed."
        ),
        "lead_problem_cap_title": "Not today",
        "lead_problem_back": "Go back",
        # The imam's prep sheet
        "lead_prep_title": "Imam's prep sheet",
        "lead_prep_intro": (
            "Passages for tonight's short talk. Check each against its source before quoting."
        ),
        "lead_prep_back": "Back to the edit page",
        "lead_prep_print": "Print this sheet",
        "lead_prep_themes": "Themes, with passages from the scholars",
        "lead_prep_no_quote": "No passage is quoted for this theme.",
        "lead_prep_listen": "Verses to listen for",
        "lead_prep_duas_one": "1 du'a in this recitation",
        "lead_prep_duas_many": "{n} du'as in this recitation",
        "lead_prep_lesson": "One scholar's explanation",
        "lead_prep_copy": "Copy with citation",
        "lead_prep_copied": "Copied",
        "lead_prep_copy_failed": "Could not copy. Select the text instead.",
        "lead_prep_on_qaf": "On Qaf:",
        "lead_prep_titles": "Theme titles and notes:",
        "lead_prep_made": (
            "Quran text and the {translation} translation are shown as published. "
            "Each passage is copied by code from the named book, and its translation "
            "is this app's own, made by AI. Theme titles and the one-line notes "
            "beside themes and verses are written by AI."
        ),
        "lead_prep_empty_before": "Taraweeh has not started at this mosque yet.",
        "lead_prep_empty_complete": (
            "The Quran is complete at this mosque. There is no night to prepare for."
        ),
        "lead_prep_empty_preparing": (
            "This night's primer is still being written. Its passages appear here "
            "when it is ready, usually within a few minutes."
        ),
        "lead_prep_empty_failed": (
            "This night's primer is not ready, so there are no passages to show yet."
        ),
        "lead_prep_empty_language": (
            "This night's primer is not in Urdu yet. The English sheet is ready."
        ),
        "lead_prep_open_language": "Open it in {language}",
        "lead_prep_open_night": "Open the sheet for {night}",
        "lead_prep_look_again": "Look again",
        # The door poster
        "lead_poster_title": "Door poster",
        "lead_poster_print": "Print this poster",
        "lead_poster_back": "Back to the edit page",
        "lead_poster_tip": (
            "It fits Letter and A4 paper. In the print window, turn off headers "
            "and footers for a cleaner page."
        ),
        "lead_poster_scan": "Point your phone's camera here",
        "lead_poster_or": "or open",
        "lead_poster_free": "No app, no login.",
        "lead_poster_qr_title": "QR code to tonight's taraweeh page for {name}",
    },
    "ur": {
        # The imam's prep sheet follows the reader's language.
        "lead_prep_title": "امام کے لیے تیاری کا صفحہ",
        "lead_prep_intro": (
            "آج رات کے مختصر بیان کے لیے اقتباسات۔ "
            "نقل کرنے سے پہلے ہر اقتباس کو اس کے اصل ماخذ سے ملا لیں۔"
        ),
        "lead_prep_back": "ترمیم کے صفحے پر واپس",
        "lead_prep_print": "یہ صفحہ پرنٹ کریں",
        "lead_prep_themes": "موضوعات اور علماء کے اقتباسات",
        "lead_prep_no_quote": "اس موضوع پر کوئی اقتباس شامل نہیں۔",
        "lead_prep_listen": "غور سے سننے کی آیات",
        "lead_prep_duas_one": "اس تلاوت میں 1 دعا",
        "lead_prep_duas_many": "اس تلاوت میں {n} دعائیں",
        "lead_prep_lesson": "ایک عالم کی تشریح",
        "lead_prep_copy": "حوالے کے ساتھ کاپی کریں",
        "lead_prep_copied": "کاپی ہو گیا",
        "lead_prep_copy_failed": "کاپی نہیں ہو سکا۔ متن خود منتخب کر لیں۔",
        "lead_prep_on_qaf": "Qaf پر:",
        "lead_prep_titles": "موضوعات کے عنوان اور وضاحتیں:",
        "lead_prep_made": (
            "قرآن کا متن اور ترجمہ ({translation}) جیسے شائع ہوئے ویسے ہی ہیں۔ "
            "ہر اقتباس کوڈ نے اصل کتاب سے نقل کیا ہے، اور اس کا ترجمہ اس ایپ کا اپنا ہے، "
            "جو اے آئی نے کیا۔ موضوعات کے عنوان، اور موضوعات اور آیات کے ساتھ دی گئی "
            "ایک سطری وضاحتیں اے آئی نے لکھی ہیں۔"
        ),
        "lead_prep_empty_before": "اس مسجد میں تراویح ابھی شروع نہیں ہوئی۔",
        "lead_prep_empty_complete": (
            "اس مسجد میں قرآن مکمل ہو چکا ہے۔ تیاری کے لیے کوئی رات باقی نہیں۔"
        ),
        "lead_prep_empty_preparing": (
            "اس رات کا پرائمر ابھی لکھا جا رہا ہے۔ تیار ہوتے ہی اس کے اقتباسات یہاں "
            "نظر آئیں گے، عموماً چند منٹ میں۔"
        ),
        "lead_prep_empty_failed": (
            "اس رات کا پرائمر تیار نہیں، اس لیے ابھی دکھانے کو کوئی اقتباس نہیں۔"
        ),
        "lead_prep_empty_language": (
            "اس رات کا پرائمر ابھی اردو میں نہیں۔ انگریزی صفحہ تیار ہے۔"
        ),
        "lead_prep_open_language": "{language} میں کھولیں",
        "lead_prep_open_night": "{night} کا صفحہ کھولیں",
        "lead_prep_look_again": "دوبارہ دیکھیں",
        # Setting tonight's range, from and to (added 10 Dec 2026). The edit page
        # is shown in English today; these are ready for when it is not.
        "lead_edit_ayahs_one": "1 آیت",
        "lead_size": "تقریباً {quarters} ربع ({juz} پارہ)",
        "lead_size_one": "تقریباً 1 ربع (1/8 پارہ)",
        "lead_size_small": "آدھے ربع سے کم",
        "lead_edit_usual": "یہ ”{preset}“ کے منصوبے کے مطابق ہے۔",
        "lead_edit_overridden_range": (
            "یہ حصہ آپ نے خود مقرر کیا ہے۔ منصوبے کے مطابق {from_key} سے {to_key} تک ہے۔"
        ),
        "lead_edit_range_help": (
            "منتخب کریں کہ آج رات کی تلاوت کہاں سے شروع اور کہاں ختم ہوگی۔ "
            "جب تک آپ محفوظ نہ کریں، کچھ نہیں بدلتا۔"
        ),
        "lead_edit_from_legend": "آغاز: آج رات کہاں سے شروع ہوگی",
        "lead_edit_from_hint": (
            "منصوبے کے مطابق آج رات {planned} سے شروع ہوتی ہے۔ اسے صرف تب بدلیں "
            "جب آپ کی مسجد آج کہیں اور سے شروع کرے۔"
        ),
        "lead_edit_end_legend": "اختتام: آج رات کہاں ختم ہوگی",
        "lead_edit_end_hint": (
            "آج رات اپنے آغاز سے لے کر ڈیڑھ پارے بعد تک کہیں بھی ختم ہو سکتی ہے۔ "
            "اگر آپ آغاز بدلیں اور اسے نہ چھیڑیں تو اختتام بھی اسی حساب سے آگے پیچھے ہو جاتا ہے۔"
        ),
        "lead_edit_quick_juz": "یا کسی پارے کے شروع سے آغاز کریں",
        "lead_edit_quick_juz_none": "پارہ منتخب کریں",
        "lead_edit_quick_juz_n": "پارہ {n} ({start} سے شروع)",
        "lead_edit_quick_use": "لگائیں",
        "lead_edit_quick_use_juz": "یہ پارہ لگائیں",
        "lead_edit_quick_end": "یا آغاز سے مقدار منتخب کریں",
        "lead_edit_quick_end_none": "مقدار منتخب کریں",
        "lead_edit_quick_end_quarter": "اسی ربع کے آخر تک",
        "lead_edit_quick_end_juz": "8 ربع (ایک پارہ)",
        "lead_edit_quick_end_most": "12 ربع (ایک رات کی زیادہ سے زیادہ مقدار)",
        "lead_edit_quick_use_end": "یہ مقدار لگائیں",
        "lead_edit_save_range": "آج رات کا حصہ محفوظ کریں",
        "lead_edit_reset": "منصوبے پر واپس جائیں ({from_key} سے {to_key} تک)",
        "lead_err_start_invalid": "آغاز کے لیے سورت اور آیت منتخب کریں۔",
        "lead_err_end_before": (
            "آج رات {start} سے شروع ہوگی، اس لیے اس سے پہلے ختم نہیں ہو سکتی۔"
        ),
        "lead_err_confirm_last": (
            "ابھی کچھ محفوظ نہیں ہوا۔ اگر آج واقعی آخری رات ہے تو تصدیق کے لیے نیچے کے "
            "خانے پر نشان لگائیں، پھر دوبارہ محفوظ کریں۔"
        ),
        "lead_saved_range": "محفوظ ہو گیا۔ آج رات اب {start} سے {end} تک ہے۔",
        "lead_saved_reset": "محفوظ ہو گیا۔ آج رات دوبارہ منصوبے کے مطابق ہے: {start} سے {end} تک۔",
        "lead_saved_primer": "اگر یہ حصہ نیا ہے تو اس کا پرائمر لکھنے میں چند منٹ لگتے ہیں۔",
        "lead_preview_same_range": "آج رات کا حصہ پہلے ہی یہی ہے، اس لیے کچھ نہیں بدلے گا۔",
        "lead_preview_tonight": (
            "آج رات (رات {n}) {from_key} سے {to_key} تک ہوگی: {ayahs}۔"
        ),
        "lead_preview_tonight_was": "ابھی یہ {ayahs} ہے۔",
        "lead_preview_size": "یہ {size} ہے۔",
        "lead_preview_on_plan": "آج رات کا منصوبہ یہی ہے۔",
        "lead_preview_vs_more": "یہ منصوبے ({from_key} سے {to_key} تک) سے {ayahs} زیادہ ہے۔",
        "lead_preview_vs_less": "یہ منصوبے ({from_key} سے {to_key} تک) سے {ayahs} کم ہے۔",
        "lead_preview_vs_same": "اس میں اتنی ہی آیات ہیں جتنی منصوبے ({from_key} سے {to_key} تک) میں۔",
        "lead_preview_skipped": (
            "یہ منصوبے کے آغاز سے {ayahs} بعد شروع ہوتا ہے، اس لیے {from_key} سے {to_key} تک "
            "کا حصہ نہ آج رات میں آئے گا نہ بعد کی کسی رات میں۔"
        ),
        "lead_preview_again": (
            "یہ منصوبے کے آغاز ({plan_from}) سے {ayahs} پہلے شروع ہوتا ہے، اس لیے آج سے آگے کی "
            "راتوں میں {from_key} سے {to_key} تک کا حصہ بھی شامل ہوگا۔"
        ),
        "lead_preview_last_tonight": (
            "آج آخری رات ہوگی: یہ حصہ قرآن کی آخری آیت پر ختم ہوتا ہے۔ کل سے صفحے پر "
            "”ختمِ قرآن مکمل“ لکھا آئے گا، اور مقرر کرنے کو کوئی حصہ باقی نہیں رہے گا۔"
        ),
        "lead_preview_confirm_last": "جی ہاں، اس مسجد میں آج آخری رات ہے",
        # The door poster is bilingual.
        "lead_poster_scan": "اپنے فون کے کیمرے سے اسکین کریں",
        "lead_poster_free": "نہ کوئی ایپ، نہ لاگ اِن۔",
    },
    # Arabic (12 Dec 2026): the same lines as the Urdu, in the English order.
    # "Range" is "مقدار التلاوة"; a quarter of a hizb is "ربع الحزب".
    "ar": {
        # Setting tonight's range, from and to. The edit page is shown in English
        # today; these are ready for when it is not.
        "lead_edit_ayahs_one": "آية واحدة",
        "lead_size": "نحو {quarters} من أرباع الحزب ({juz} جزء)",
        "lead_size_one": "نحو ربع حزب واحد (1/8 جزء)",
        "lead_size_small": "أقل من نصف ربع حزب",
        "lead_edit_usual": "هذا ما تقتضيه خطة «{preset}».",
        "lead_edit_overridden_range": (
            "حددت هذا المقدار بنفسك. والخطة من {from_key} إلى {to_key}."
        ),
        "lead_edit_range_help": (
            "اختر من أين تبدأ تلاوة الليلة وأين تنتهي. "
            "ولن يتغير شيء حتى تضغط زر الحفظ."
        ),
        "lead_edit_from_legend": "البداية: من أين تبدأ الليلة",
        "lead_edit_from_hint": (
            "حسب الخطة تبدأ الليلة عند {planned}. لا تغير هذا إلا إذا كان مسجدك "
            "سيبدأ الليلة من موضع آخر."
        ),
        "lead_edit_end_legend": "النهاية: أين تنتهي الليلة",
        "lead_edit_end_hint": (
            "يمكن أن تنتهي الليلة في أي موضع من بدايتها إلى جزء ونصف بعدها. "
            "وإذا غيرت البداية وتركت هذا كما هو، تحركت النهاية معها."
        ),
        "lead_edit_quick_juz": "أو ابدأ من أول أحد الأجزاء",
        "lead_edit_quick_juz_none": "اختر جزءا",
        "lead_edit_quick_juz_n": "الجزء {n} (يبدأ عند {start})",
        "lead_edit_quick_use": "استخدم",
        "lead_edit_quick_use_juz": "استخدم هذا الجزء",
        "lead_edit_quick_end": "أو اختر مقدارا من البداية",
        "lead_edit_quick_end_none": "اختر مقدارا",
        "lead_edit_quick_end_quarter": "إلى نهاية الربع",
        "lead_edit_quick_end_juz": "8 أرباع (جزء واحد)",
        "lead_edit_quick_end_most": "12 ربعا (أقصى مقدار لليلة واحدة)",
        "lead_edit_quick_use_end": "استخدم هذا المقدار",
        "lead_edit_save_range": "احفظ مقدار الليلة",
        "lead_edit_reset": "العودة إلى الخطة (من {from_key} إلى {to_key})",
        "lead_err_start_invalid": "اختر سورة وآية تبدأ منها.",
        "lead_err_end_before": "ستبدأ الليلة عند {start}، فلا يمكن أن تنتهي قبل ذلك.",
        "lead_err_confirm_last": (
            "لم يحفظ شيء بعد. ضع علامة في المربع أدناه لتؤكد أن الليلة هي الليلة "
            "الأخيرة، ثم احفظ مرة أخرى."
        ),
        "lead_saved_range": "تم الحفظ. تمتد الليلة الآن من {start} إلى {end}.",
        "lead_saved_reset": "تم الحفظ. عادت الليلة إلى الخطة: من {start} إلى {end}.",
        "lead_saved_primer": "إذا كان هذا المقدار جديدا، فإن كتابة موجزه تستغرق بضع دقائق.",
        "lead_preview_same_range": "هذا هو مقدار الليلة كما هو، فلن يتغير شيء.",
        "lead_preview_tonight": "ستمتد الليلة (الليلة {n}) من {from_key} إلى {to_key}: {ayahs}.",
        "lead_preview_tonight_was": "وهي الآن {ayahs}.",
        "lead_preview_size": "وهذا {size}.",
        "lead_preview_on_plan": "هذه هي خطة الليلة.",
        "lead_preview_vs_more": (
            "وهذا يزيد على الخطة (من {from_key} إلى {to_key}) بمقدار {ayahs}."
        ),
        "lead_preview_vs_less": (
            "وهذا ينقص عن الخطة (من {from_key} إلى {to_key}) بمقدار {ayahs}."
        ),
        "lead_preview_vs_same": (
            "وهذا بعدد آيات الخطة نفسه (من {from_key} إلى {to_key})."
        ),
        "lead_preview_skipped": (
            "يبدأ هذا بعد بداية الخطة بمقدار {ayahs}، فلن يكون المقطع من {from_key} "
            "إلى {to_key} في الليلة ولا في أي ليلة بعدها."
        ),
        "lead_preview_again": (
            "يبدأ هذا قبل بداية الخطة ({plan_from}) بمقدار {ayahs}، فستشمل الليالي "
            "من الليلة فصاعدا المقطع من {from_key} إلى {to_key} أيضا."
        ),
        "lead_preview_last_tonight": (
            "ستكون الليلة هي الأخيرة: فهذا المقدار ينتهي عند آخر آية في القرآن. ومن "
            "الغد ستعرض الصفحة «تم ختم القرآن»، ولن يبقى مقدار لتحديده."
        ),
        "lead_preview_confirm_last": "نعم، الليلة هي الليلة الأخيرة في هذا المسجد",
        # The imam's prep sheet follows the reader's language.
        "lead_prep_title": "ورقة تحضير الإمام",
        "lead_prep_intro": (
            "مقاطع لخاطرة الليلة القصيرة. "
            "قابل كل مقطع بمصدره قبل أن تقتبس منه."
        ),
        "lead_prep_back": "العودة إلى صفحة التعديل",
        "lead_prep_print": "اطبع هذه الورقة",
        "lead_prep_themes": "الموضوعات، مع مقاطع من كلام العلماء",
        "lead_prep_no_quote": "لا مقطع مقتبس لهذا الموضوع.",
        "lead_prep_listen": "آيات تستحق الإنصات",
        "lead_prep_duas_one": "دعاء واحد في هذه التلاوة",
        "lead_prep_duas_many": "الأدعية في هذه التلاوة ({n})",
        "lead_prep_lesson": "شرح أحد العلماء",
        "lead_prep_copy": "انسخ مع ذكر المصدر",
        "lead_prep_copied": "تم النسخ",
        "lead_prep_copy_failed": "تعذر النسخ. حدد النص بنفسك.",
        "lead_prep_on_qaf": "في Qaf:",
        "lead_prep_titles": "عناوين الموضوعات والتعليقات:",
        "lead_prep_made": (
            "نص القرآن وترجمة {translation} معروضان كما صدرا. "
            "وكل مقطع نقلته الشيفرة البرمجية من الكتاب المسمى، بنصه العربي. "
            "أما عناوين الموضوعات والتعليقات القصيرة بجانب الموضوعات والآيات "
            "فكتبها الذكاء الاصطناعي بالإنجليزية ثم ترجمها إلى العربية."
        ),
        "lead_prep_empty_before": "لم تبدأ التراويح في هذا المسجد بعد.",
        "lead_prep_empty_complete": (
            "تم ختم القرآن في هذا المسجد، فلا ليلة للتحضير لها."
        ),
        "lead_prep_empty_preparing": (
            "ما زال موجز هذه الليلة قيد الكتابة. وستظهر مقاطعه هنا حين يجهز، "
            "عادة في غضون بضع دقائق."
        ),
        "lead_prep_empty_failed": (
            "موجز هذه الليلة غير جاهز، فلا مقاطع لعرضها بعد."
        ),
        "lead_prep_empty_language": (
            "موجز هذه الليلة غير متوفر بالعربية بعد. والورقة الإنجليزية جاهزة."
        ),
        "lead_prep_open_language": "افتحها بلغة {language}",
        "lead_prep_open_night": "افتح ورقة {night}",
        "lead_prep_look_again": "تحقق مرة أخرى",
        # The door poster.
        "lead_poster_scan": "وجه كاميرا هاتفك إلى هنا",
        "lead_poster_free": "بلا تطبيق، وبلا تسجيل دخول.",
    },
}
