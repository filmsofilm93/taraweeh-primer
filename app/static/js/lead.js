/* Small helpers for the mosque lead's pages. Every page works without this
   file: it only saves a tap here and there.

   - Create a mosque: pre-select the browser's time zone; ignore a double tap.
   - The page that shows a new PIN: a refresh or the Back button asks for the
     page without the PIN.
   - Edit: keep each ayah box inside its surah, show the preview of a change
     in place without loading the page again, and fill the From and To boxes
     in when the server works a range out (the end that follows a moved
     start, a quick choice).
   - Prep sheet: "Copy with citation" under each quote.
   - Copy-the-link and print buttons. */
(function () {
  'use strict';

  /* ---- Time zone: start with the browser's own, and check what is typed ---- */
  var zone = document.querySelector('[data-zone-input]');
  if (zone) {
    var list = document.getElementById(zone.getAttribute('list'));
    var known = {};
    if (list) {
      Array.prototype.forEach.call(list.options, function (option) {
        known[option.value] = true;
      });
    }
    if (!zone.value) {
      try {
        var guess = Intl.DateTimeFormat().resolvedOptions().timeZone;
        if (guess && known[guess]) {
          zone.value = guess;
        }
      } catch (e) { /* an old browser: the field simply stays empty */ }
    }
    var checkZone = function () {
      var ok = !zone.value || known[zone.value.trim()];
      zone.setCustomValidity(ok ? '' : zone.getAttribute('data-zone-error'));
    };
    zone.addEventListener('input', checkZone);
    zone.addEventListener('change', checkZone);
  }

  /* ---- Create a mosque: a second tap on the button must not make a second mosque ---- */
  var newForm = document.querySelector('[data-new-form]');
  if (newForm) {
    var sent = false;
    newForm.addEventListener('submit', function (event) {
      if (sent) { event.preventDefault(); }
      sent = true;
    });
    // Coming back with the Back button, the form may be sent again.
    window.addEventListener('pageshow', function () { sent = false; });
  }

  /* ---- The new PIN is shown once ----
     The page with the PIN is the answer to the "create a mosque" form. Left
     alone, a refresh would send that form again, and the Back button could
     bring the page back out of the browser's memory. So:
     - the page takes its own plain address, which shows everything except
       the PIN, and a refresh or Back asks for that instead;
     - a page the browser does bring back from its memory is wiped of the
       PIN at once and loaded again.
     (The PIN is not wiped when the lead merely leaves the page: someone who
     switches to a notes app to write it down must find it still there.)
     Without this script the server still refuses to make a second mosque
     from a form sent twice, and still shows the PIN only once. */
  var once = document.querySelector('[data-shown-once]');
  if (once) {
    var plain = once.getAttribute('data-shown-once');
    try {
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, '', plain);
      }
    } catch (e) { /* the address simply stays as it was */ }
    window.addEventListener('pageshow', function (event) {
      if (event.persisted) {
        once.textContent = '';
        window.location.replace(plain);
      }
    });
  }

  /* ---- Tonight's range: each ayah box follows its surah ----
     The From and To pickers are a surah list and an ayah box each. Every
     surah in the list says how many ayahs it has, so the box can be kept
     inside it. The server checks everything again. */
  var pickers = {};
  var eachPicker = document.querySelectorAll('[data-verse-picker]');
  Array.prototype.forEach.call(eachPicker, function (box) {
    var surah = box.querySelector('[data-surah-select]');
    var ayah = box.querySelector('[data-ayah-input]');
    if (!surah || !ayah) { return; }
    var setBounds = function () {
      var option = surah.options[surah.selectedIndex];
      if (!option) { return; }
      ayah.min = option.getAttribute('data-min');
      ayah.max = option.getAttribute('data-max');
    };
    setBounds();
    surah.addEventListener('change', function () {
      setBounds();
      // A new surah to start from begins at its first ayah.
      if (box.hasAttribute('data-first-ayah')) { ayah.value = ayah.min; return; }
      var value = parseInt(ayah.value, 10);
      if (isNaN(value) || value > +ayah.max) { ayah.value = ayah.max; }
      if (value < +ayah.min) { ayah.value = ayah.min; }
    });
    pickers[box.getAttribute('data-verse-picker')] = {
      get: function () { return surah.value + ':' + ayah.value; },
      set: function (key) {
        var parts = String(key).split(':');
        surah.value = parts[0];
        setBounds();
        ayah.value = parts[1];
      }
    };
  });

  /* ---- Preview a change in place ----
     The form's own "See what changes" button does the same with a full page
     load; this asks the server for the preview alone. Anything unexpected
     (a signed-out session, an expired form) falls back to that page load. */
  var forms = document.querySelectorAll('[data-preview-form]');
  Array.prototype.forEach.call(forms, function (form) {
    var slot = document.getElementById(form.getAttribute('data-preview-target'));
    if (!slot || !window.fetch || !window.FormData) { return; }
    var isRange = form.hasAttribute('data-range-form') && pickers.from && pickers.end;
    var latest = 0;
    var timer = null;

    var shown = function () {
      return isRange ? pickers.from.get() + ' ' + pickers.end.get() : '';
    };

    /* The server answered with the range it worked out: show it in the
       pickers, and note it as what they held "as the page left the server".
       Not if the lead has typed on since the question was sent: what they
       typed stands, and the next answer will be about that. */
    var fillRange = function (sent) {
      var range = slot.querySelector('[data-range-from]');
      if (!isRange || !range || shown() !== sent) { return; }
      var from = range.getAttribute('data-range-from');
      var to = range.getAttribute('data-range-to');
      pickers.from.set(from);
      pickers.end.set(to);
      var wasFrom = form.querySelector('[data-was="from"]');
      var wasEnd = form.querySelector('[data-was="end"]');
      if (wasFrom) { wasFrom.value = from; }
      if (wasEnd) { wasEnd.value = to; }
      Array.prototype.forEach.call(form.querySelectorAll('[data-quick]'), function (list) {
        list.value = '';
      });
    };

    var preview = function (thenFocus, quick) {
      var mine = ++latest;
      var sent = shown();
      var data = new FormData(form);
      data.set('action', 'preview');
      if (quick) { data.set('quick', quick); }
      fetch(form.getAttribute('action').split('#')[0], {
        method: 'POST',
        body: data,
        credentials: 'same-origin',
        headers: { 'X-Requested-With': 'fetch' }
      }).then(function (response) {
        if (response.redirected || !response.headers.get('X-Fragment')) {
          throw new Error('not a preview');
        }
        return response.text();
      }).then(function (html) {
        if (mine !== latest) { return; }   // a newer answer is on its way
        slot.innerHTML = html;
        fillRange(sent);
        if (thenFocus) {
          var box = slot.querySelector('.preview') || slot;
          if (box.scrollIntoView) { box.scrollIntoView({ block: 'nearest' }); }
          if (box.focus) { box.focus({ preventScroll: true }); }
        }
      }).catch(function () {
        if (thenFocus && mine === latest) { form.submit(); }
      });
    };

    form.addEventListener('change', function (event) {
      var target = event.target;
      // A tick inside the preview (the "last night" box) is an answer, not a change to preview.
      if (target && slot.contains(target)) { return; }
      window.clearTimeout(timer);
      var quick = target && target.getAttribute ? target.getAttribute('data-quick') : null;
      if (quick) {
        // A quick choice ("start of juz 5", "8 quarters") is worked out by the server at once.
        if (target.value) { preview(false, quick); }
        return;
      }
      timer = window.setTimeout(function () { preview(false); }, 250);
    });
    form.addEventListener('submit', function (event) {
      var button = event.submitter;
      if (button && (button.value === 'preview' || button.name === 'quick')) {
        event.preventDefault();
        window.clearTimeout(timer);
        preview(button.name !== 'quick', button.name === 'quick' ? button.value : null);
      }
    });
  });

  /* ---- Copy the link ---- */
  var copies = document.querySelectorAll('[data-copy]');
  Array.prototype.forEach.call(copies, function (button) {
    if (!navigator.clipboard || !navigator.clipboard.writeText) { return; }
    button.hidden = false;
    button.addEventListener('click', function () {
      navigator.clipboard.writeText(button.getAttribute('data-copy')).then(function () {
        var label = button.textContent;
        button.textContent = button.getAttribute('data-copied');
        window.setTimeout(function () { button.textContent = label; }, 2000);
      });
    });
  });

  /* ---- Prep sheet: "Copy with citation" ----
     Puts a quote's Arabic, the app's translation and the citation on the
     clipboard, read from the page itself so the text is exactly what is shown. */
  var copyText = function (text, done, failed) {
    var byHand = function () {
      var box = document.createElement('textarea');
      box.value = text;
      box.setAttribute('readonly', '');
      box.style.position = 'fixed';
      box.style.top = '0';
      box.style.opacity = '0';
      document.body.appendChild(box);
      box.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      document.body.removeChild(box);
      if (ok) { done(); } else { failed(); }
    };
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, byHand);
    } else {
      byHand();
    }
  };
  var quoteText = function (quote) {
    var part = function (name) {
      var element = quote.querySelector('[data-part="' + name + '"]');
      return element ? element.textContent.trim() : '';
    };
    var blocks = [];
    if (part('arabic')) { blocks.push(part('arabic')); }
    if (part('translation')) {
      blocks.push((part('label') ? part('label') + ': ' : '') + part('translation'));
    }
    var source = [part('citation'), part('link')].filter(Boolean).join('\n');
    if (source) { blocks.push(source); }
    return blocks.join('\n\n');
  };
  var quoteButtons = document.querySelectorAll('[data-copy-quote]');
  Array.prototype.forEach.call(quoteButtons, function (button) {
    var quote = button.closest ? button.closest('[data-quote]') : null;
    if (!quote) { return; }
    var status = quote.querySelector('[role="status"]');
    var label = button.textContent;
    button.hidden = false;
    button.addEventListener('click', function () {
      copyText(quoteText(quote), function () {
        button.textContent = button.getAttribute('data-copied');
        if (status) { status.textContent = ''; }
        window.setTimeout(function () { button.textContent = label; }, 2000);
      }, function () {
        if (status) { status.textContent = button.getAttribute('data-failed'); }
      });
    });
  });

  /* ---- Print the poster or the prep sheet ---- */
  var printers = document.querySelectorAll('[data-print]');
  Array.prototype.forEach.call(printers, function (button) {
    button.hidden = false;
    button.addEventListener('click', function () { window.print(); });
  });
})();
