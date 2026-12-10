/* The reader's pages: story cards, sheets, audio, sharing and text size.

   Plain JavaScript, no library and no build step. The page works without this
   file: the cards are stacked, sheets are sections reached by ordinary links,
   and a play button is a link to the recording. This script only improves it.

   Behaviour from the build brief:
   - tap or swipe to move between cards, with Back and Next and the arrow keys
     as equals; the address carries the card number (#card-3);
   - sheets close by button, swipe or Escape and return focus to their opener;
   - one recording plays at a time, stops when the card changes, never autoplays;
   - the text size has three steps and is remembered on the device;
   - the ring fills once when the cover opens (CSS switches it off under
     reduced motion). */
(function () {
  'use strict';

  var root = document.documentElement;
  var rtl = root.getAttribute('dir') === 'rtl';
  var app = document.getElementById('app');

  function all(selector, scope) {
    return Array.prototype.slice.call((scope || document).querySelectorAll(selector));
  }

  // -- Text size: three steps, remembered ------------------------------------

  var sizeButton = document.querySelector('[data-text-size]');
  function currentSize() {
    var value = parseInt(root.getAttribute('data-size') || '1', 10);
    return value >= 1 && value <= 3 ? value : 1;
  }
  function labelSize() {
    if (!sizeButton) return;
    var label = sizeButton.getAttribute('data-label') || '';
    sizeButton.setAttribute('aria-label', label.replace('{step}', String(currentSize())));
  }
  if (sizeButton) {
    labelSize();
    sizeButton.addEventListener('click', function () {
      var next = (currentSize() % 3) + 1;
      if (next === 1) root.removeAttribute('data-size');
      else root.setAttribute('data-size', String(next));
      try { localStorage.setItem('tp-size', String(next)); } catch (err) { /* private mode */ }
      labelSize();
    });
  }

  // -- Audio: one clip at a time, never on its own ---------------------------

  var player = null;
  var playing = null; // the button whose verse is playing

  function setPlaying(button, on) {
    if (!button) return;
    button.classList.toggle('is-playing', on);
    button.setAttribute('aria-pressed', on ? 'true' : 'false');
    var label = button.querySelector('.play-label');
    if (label) label.textContent = button.getAttribute(on ? 'data-pause' : 'data-play');
  }
  function stopAudio() {
    if (player) player.pause();
    setPlaying(playing, false);
    playing = null;
  }
  function audioFailed(button) {
    if (!button) return;
    setPlaying(button, false);
    button.classList.add('is-broken');
    var label = button.querySelector('.play-label');
    if (label) label.textContent = button.getAttribute('data-error');
    if (playing === button) playing = null;
  }
  function toggleAudio(button) {
    if (playing === button) { stopAudio(); return; }
    stopAudio();
    if (!player) {
      player = new Audio();
      player.preload = 'none';
      player.addEventListener('ended', function () { setPlaying(playing, false); playing = null; });
      player.addEventListener('error', function () { audioFailed(playing); });
    }
    button.classList.remove('is-broken');
    player.src = button.getAttribute('href');
    playing = button;
    setPlaying(button, true);
    var started = player.play();
    if (started && started.catch) started.catch(function () { audioFailed(button); });
  }
  all('[data-audio]').forEach(function (button) {
    button.setAttribute('role', 'button');
    button.setAttribute('aria-pressed', 'false');
  });

  // -- Sheets ----------------------------------------------------------------

  var open = []; // the open sheets, bottom first: {el, opener, y}
  // Going back in the history must not move the page; where it stands is ours to keep.
  try { history.scrollRestoration = 'manual'; } catch (err) { /* ignore */ }
  // History entries this page view made for its sheets carry this mark, so an
  // entry left over from before a reload is never mistaken for an open sheet.
  var visit = String(Date.now()) + Math.random().toString(16).slice(2);

  function topSheet() { return open.length ? open[open.length - 1] : null; }

  function showSheet(sheet, opener) {
    if (!sheet || open.some(function (item) { return item.el === sheet; })) return;
    var below = topSheet();
    if (below) below.el.inert = true;
    else if (app) app.inert = true;
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    sheet.classList.add('is-open');
    sheet.style.zIndex = String(40 + open.length);
    document.body.classList.add('has-sheet');
    open.push({ el: sheet, opener: opener || null, y: window.pageYOffset });
    try { history.pushState({ tpSheets: open.length, tpVisit: visit }, ''); } catch (err) { /* ignore */ }

    var body = sheet.querySelector('.sheet-body');
    if (body) body.scrollTop = 0;
    // "Read on" opens at the quoted sentences, with a little of what comes before in view.
    var main = sheet.querySelector('[data-readon-main]');
    var quoted = main && (main.querySelector('mark') || main);
    if (quoted && body) {
      var gap = quoted.getBoundingClientRect().top - body.getBoundingClientRect().top;
      body.scrollTop = Math.max(0, gap - 72);
    }
    var close = sheet.querySelector('[data-sheet-close]');
    (close || sheet).focus({ preventScroll: true });
  }

  function hideTop() {
    var item = open.pop();
    if (!item) return;
    if (playing && item.el.contains(playing)) stopAudio();
    item.el.classList.remove('is-open');
    item.el.removeAttribute('role');
    item.el.removeAttribute('aria-modal');
    var panel = item.el.querySelector('.sheet-panel');
    if (panel) panel.style.transform = '';
    var below = topSheet();
    if (below) below.el.inert = false;
    else {
      if (app) app.inert = false;
      document.body.classList.remove('has-sheet');
    }
    settle(item, !below);
  }

  // Put the reader back where they were: focus on what opened the sheet, the
  // card scrolled as it was. Closing goes back one step in the history, and a
  // browser then jumps to the "#card-N" in the address and focuses that card,
  // a moment after our own code has run. So this is done now and once more
  // after the browser has had its turn.
  function settle(item, last) {
    function put() {
      if (last && Math.abs(window.pageYOffset - item.y) > 1) window.scrollTo(0, item.y);
      if (item.opener && document.contains(item.opener) && document.activeElement !== item.opener) {
        item.opener.focus({ preventScroll: true });
      }
    }
    put();
    window.setTimeout(put, 0);
    if (window.requestAnimationFrame) window.requestAnimationFrame(function () { window.setTimeout(put, 0); });
  }

  // Closing goes through the browser's history, so the phone's Back button
  // closes a sheet too.
  function sheetsIn(state) {
    return state && state.tpVisit === visit ? state.tpSheets || 0 : 0;
  }
  function closeSheet() {
    if (!open.length) return;
    if (sheetsIn(history.state) === open.length) history.back();
    else hideTop();
  }
  window.addEventListener('popstate', function (event) {
    var wanted = sheetsIn(event.state);
    while (open.length > wanted) hideTop();
  });

  all('.sheet').forEach(function (sheet) {
    // A tap on the dimmed area outside the panel closes the sheet.
    sheet.addEventListener('click', function (event) {
      if (event.target === sheet) closeSheet();
    });
    // Swipe down on the sheet's head (or from the top of its text) closes it.
    var panel = sheet.querySelector('.sheet-panel');
    var head = sheet.querySelector('.sheet-head');
    var body = sheet.querySelector('.sheet-body');
    var start = null;
    sheet.addEventListener('touchstart', function (event) {
      if (event.touches.length !== 1) { start = null; return; }
      var inHead = head && head.contains(event.target);
      if (!inHead && body && body.scrollTop > 0) { start = null; return; }
      start = { x: event.touches[0].clientX, y: event.touches[0].clientY, head: inHead };
    }, { passive: true });
    sheet.addEventListener('touchmove', function (event) {
      if (!start || !start.head || !panel) return;
      var dy = event.touches[0].clientY - start.y;
      panel.style.transform = dy > 0 ? 'translateY(' + dy + 'px)' : '';
    }, { passive: true });
    sheet.addEventListener('touchend', function (event) {
      if (!start) return;
      var touch = event.changedTouches[0];
      var dy = touch.clientY - start.y;
      var dx = touch.clientX - start.x;
      start = null;
      if (dy > 90 && dy > Math.abs(dx) * 2) closeSheet();
      else if (panel) panel.style.transform = '';
    });
  });

  // "Show more of the book": the passages beyond the nearest two each side.
  function showMore(button) {
    var sheet = button.closest('.sheet');
    var readon = sheet && sheet.querySelector('.readon');
    if (!readon) return;
    var body = sheet.querySelector('.sheet-body');
    var main = readon.querySelector('[data-readon-main]');
    var before = main ? main.getBoundingClientRect().top : 0;
    readon.classList.add('is-expanded');
    // Keep the reader's place: earlier passages appear above what they were reading.
    if (main && body) body.scrollTop += main.getBoundingClientRect().top - before;
    var holder = button.closest('.readon-more');
    if (holder) holder.hidden = true;
    var close = sheet.querySelector('[data-sheet-close]');
    if (close) close.focus({ preventScroll: true });
  }

  // -- Cards -----------------------------------------------------------------

  var cardsHost = document.querySelector('.cards');
  var cards = cardsHost ? all('.card', cardsHost) : [];
  var segments = all('.progress-seg');
  var langLink = document.querySelector('[data-lang-link]');
  var current = 0;

  function showCard(number, options) {
    if (!cards.length) return;
    number = Math.max(1, Math.min(cards.length, number || 1));
    var changed = number !== current;
    current = number;
    root.setAttribute('data-card', String(number));
    segments.forEach(function (segment, index) {
      segment.classList.toggle('is-done', index < number - 1);
      segment.classList.toggle('is-current', index === number - 1);
    });
    if (langLink) langLink.setAttribute('href', langLink.getAttribute('data-lang-link') + '#card-' + number);
    if (!changed) return;
    stopAudio();
    if (!options || options.address !== false) {
      try { history.replaceState(history.state, '', '#card-' + number); } catch (err) { /* ignore */ }
    }
    window.scrollTo(0, 0);
    if (options && options.focus) cards[number - 1].focus({ preventScroll: true });
  }
  function go(step) { showCard(current + step, { focus: true }); }

  function cardFromHash() {
    var match = /^#card-(\d+)$/.exec(location.hash);
    return match ? parseInt(match[1], 10) : null;
  }

  if (cards.length) {
    showCard(cardFromHash() || 1, { address: false });
    window.addEventListener('hashchange', function () {
      var wanted = cardFromHash();
      if (wanted) showCard(wanted, { address: false });
    });

    // Arrow keys. On a right-to-left page the next card is to the left.
    document.addEventListener('keydown', function (event) {
      if (open.length || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      var tag = (event.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (event.key === 'ArrowRight') { go(rtl ? -1 : 1); event.preventDefault(); }
      else if (event.key === 'ArrowLeft') { go(rtl ? 1 : -1); event.preventDefault(); }
    });

    // Swipe sideways. Pages turn the way the language reads.
    var touch = null;
    cardsHost.addEventListener('touchstart', function (event) {
      touch = event.touches.length === 1
        ? { x: event.touches[0].clientX, y: event.touches[0].clientY, t: Date.now() }
        : null;
    }, { passive: true });
    cardsHost.addEventListener('touchend', function (event) {
      if (!touch) return;
      var end = event.changedTouches[0];
      var dx = end.clientX - touch.x;
      var dy = end.clientY - touch.y;
      var quick = Date.now() - touch.t < 700;
      touch = null;
      if (!quick || Math.abs(dx) < 56 || Math.abs(dx) < Math.abs(dy) * 1.8) return;
      var forward = rtl ? dx > 0 : dx < 0;
      go(forward ? 1 : -1);
    });

    // Tap: the leading third of the card goes back, the rest goes on. A tap
    // on a link, a button or a fold-out is left alone, and so is selected text.
    cardsHost.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button) return;
      if (event.target.closest('a, button, summary, input, select, textarea, label, audio, [data-no-tap]')) return;
      var selection = window.getSelection ? String(window.getSelection()) : '';
      if (selection) return;
      var box = cardsHost.getBoundingClientRect();
      var share = (event.clientX - box.left) / Math.max(box.width, 1);
      if (rtl) share = 1 - share;
      go(share < 0.3 ? -1 : 1);
    });

    // The ring fills once: after its first run the animation class goes away.
    var ring = document.querySelector('.moonring--fill');
    if (ring) window.setTimeout(function () { ring.classList.remove('moonring--fill'); }, 2200);
  }

  // -- One click handler for links that act as buttons -----------------------

  document.addEventListener('click', function (event) {
    var target = event.target.closest('a, button');
    if (!target) return;

    if (target.hasAttribute('data-audio')) {
      event.preventDefault();
      toggleAudio(target);
      return;
    }
    if (target.hasAttribute('data-sheet-close')) {
      event.preventDefault();
      closeSheet();
      return;
    }
    if (target.hasAttribute('data-readon-more')) {
      event.preventDefault();
      showMore(target);
      return;
    }
    var href = target.tagName === 'A' ? target.getAttribute('href') || '' : '';
    if (href.indexOf('#sheet-') === 0) {
      var sheet = document.getElementById(href.slice(1));
      if (sheet) { event.preventDefault(); showSheet(sheet, target); }
      return;
    }
    var card = /^#card-(\d+)$/.exec(href);
    if (card && cards.length) {
      event.preventDefault();
      showCard(parseInt(card[1], 10), { focus: true });
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && open.length) { event.preventDefault(); closeSheet(); }
    // A link that acts as a button answers the space bar too.
    if (event.key === ' ' && event.target.getAttribute && event.target.getAttribute('role') === 'button'
        && event.target.tagName === 'A') {
      event.preventDefault();
      event.target.click();
    }
  });

  // -- Share: the phone's own share sheet, or copy the link --------------------

  var shareButton = document.querySelector('[data-share]');
  var shareStatus = document.querySelector('[data-share-status]');
  function say(message) {
    if (!shareStatus) return;
    shareStatus.textContent = message;
    window.setTimeout(function () { if (shareStatus.textContent === message) shareStatus.textContent = ''; }, 4000);
  }
  function copyLink(url, done) {
    function byHand() {
      var field = document.querySelector('[data-share-url]');
      if (!field) return;
      var range = document.createRange();
      range.selectNodeContents(field);
      var selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      try { if (document.execCommand('copy')) done(); } catch (err) { /* the link stays selected */ }
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(done, byHand);
    else byHand();
  }
  if (shareButton) {
    shareButton.addEventListener('click', function () {
      var url = shareButton.getAttribute('data-url');
      var copied = function () { say(shareButton.getAttribute('data-copied')); };
      if (navigator.share) {
        navigator.share({
          title: shareButton.getAttribute('data-title'),
          text: shareButton.getAttribute('data-text'),
          url: url
        }).catch(function (err) {
          if (err && err.name !== 'AbortError') copyLink(url, copied);
        });
      } else {
        copyLink(url, copied);
      }
    });
  }

  // -- A primer still being prepared: look again, politely ---------------------

  var waiting = document.querySelector('[data-refresh]');
  if (waiting && window.fetch) {
    var every = Math.max(10, parseInt(waiting.getAttribute('data-refresh'), 10) || 15) * 1000;
    var tries = 0;
    var timer = window.setInterval(function () {
      tries += 1;
      if (tries > 40) { window.clearInterval(timer); return; } // ten minutes is enough
      if (document.hidden) return;
      fetch(location.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
        .then(function (response) { return response.text(); })
        .then(function (html) {
          if (html.indexOf('data-state="preparing"') === -1) location.reload();
        })
        .catch(function () { /* try again next time */ });
    }, every);
  }
})();
