/* Small helpers for the mosque lead's pages. Every page works without this
   file: it only saves a tap here and there.

   - Create a mosque: pre-select the browser's time zone; ignore a double tap.
   - The page that shows a new PIN: a refresh or the Back button asks for the
     page without the PIN.
   - Edit: keep the ayah box inside the chosen surah, and show the preview of
     a change in place, without loading the page again.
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

  /* ---- Tonight's end: the ayah box follows the chosen surah ---- */
  var surah = document.querySelector('[data-surah-select]');
  var ayah = document.querySelector('[data-ayah-input]');
  var setBounds = function () {
    var option = surah.options[surah.selectedIndex];
    if (!option) { return; }
    ayah.min = option.getAttribute('data-min');
    ayah.max = option.getAttribute('data-max');
  };
  if (surah && ayah) {
    setBounds();
    surah.addEventListener('change', function () {
      setBounds();
      var value = parseInt(ayah.value, 10);
      if (isNaN(value) || value > +ayah.max) { ayah.value = ayah.max; }
      if (value < +ayah.min) { ayah.value = ayah.min; }
    });
  }

  /* ---- Preview a change in place ----
     The form's own "See what changes" button does the same with a full page
     load; this asks the server for the preview alone. Anything unexpected
     (a signed-out session, an expired form) falls back to that page load. */
  var forms = document.querySelectorAll('[data-preview-form]');
  Array.prototype.forEach.call(forms, function (form) {
    var slot = document.getElementById(form.getAttribute('data-preview-target'));
    if (!slot || !window.fetch || !window.FormData) { return; }
    var latest = 0;
    var timer = null;

    var preview = function (thenFocus) {
      var mine = ++latest;
      var data = new FormData(form);
      data.set('action', 'preview');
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
        if (thenFocus) {
          var box = slot.querySelector('.preview') || slot;
          if (box.scrollIntoView) { box.scrollIntoView({ block: 'nearest' }); }
          if (box.focus) { box.focus({ preventScroll: true }); }
        }
      }).catch(function () {
        if (thenFocus && mine === latest) { form.submit(); }
      });
    };

    form.addEventListener('change', function () {
      window.clearTimeout(timer);
      timer = window.setTimeout(function () { preview(false); }, 250);
    });
    form.addEventListener('submit', function (event) {
      var button = event.submitter;
      if (button && button.value === 'preview') {
        event.preventDefault();
        window.clearTimeout(timer);
        preview(true);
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
