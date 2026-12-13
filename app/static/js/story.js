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
   - the language menu (a plain <details>) closes on Escape, on a tap outside it
     and when focus leaves it; every language link keeps the card the reader is on;
   - the ring fills once when the cover opens (CSS switches it off under
     reduced motion).

   Motion (the styles are in reader.css and tokens.css; only transform and
   opacity ever move):
   - turning to another card, the card that is left fades away where it stood
     while the new one settles in from the side the reader is heading for
     (mirrored on a right-to-left page); on a swipe the card follows the finger;
   - a sheet slides away when it closes, from wherever a finger left it;
   - the header takes its veil once the page has scrolled under it.
   With reduced motion set on the device none of this runs: every change is
   instant, exactly as it was before any of it was added. */
(function () {
  'use strict';

  var root = document.documentElement;
  var rtl = root.getAttribute('dir') === 'rtl';
  var app = document.getElementById('app');

  function all(selector, scope) {
    return Array.prototype.slice.call((scope || document).querySelectorAll(selector));
  }

  // Reduced motion, asked each time: the setting can change while the page is open.
  var calm = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function still() { return !!(calm && calm.matches); }

  // The header is clear at the top of a page and veiled once text has scrolled under it.
  var scrolled = null;
  function markScrolled() {
    var now = window.pageYOffset > 6;
    if (now === scrolled) return;
    scrolled = now;
    root.classList.toggle('is-scrolled', now);
  }
  window.addEventListener('scroll', markScrolled, { passive: true });
  markScrolled();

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

  // -- The language menu ------------------------------------------------------

  var langMenu = document.querySelector('[data-lang-menu]');
  if (langMenu) {
    var closeMenu = function (refocus) {
      if (!langMenu.open) return;
      langMenu.open = false;
      if (refocus) langMenu.querySelector('summary').focus();
    };
    document.addEventListener('click', function (event) {
      if (!langMenu.contains(event.target)) closeMenu(false);
    });
    langMenu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && langMenu.open) {
        event.preventDefault();
        event.stopPropagation();
        closeMenu(true);
      }
    });
    langMenu.addEventListener('focusout', function (event) {
      if (event.relatedTarget && !langMenu.contains(event.relatedTarget)) closeMenu(false);
    });
  }

  // -- The Quran's script: Uthmani or IndoPak, kept on this phone ----------------

  var scriptButtons = document.querySelectorAll('[data-quran-script]');
  function showScript() {
    var current = root.getAttribute('data-script') === 'indopak' ? 'indopak' : 'uthmani';
    Array.prototype.forEach.call(scriptButtons, function (button) {
      var on = button.getAttribute('data-quran-script') === current;
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  Array.prototype.forEach.call(scriptButtons, function (button) {
    button.addEventListener('click', function () {
      var choice = button.getAttribute('data-quran-script') === 'indopak' ? 'indopak' : 'uthmani';
      if (choice === 'indopak') root.setAttribute('data-script', 'indopak');
      else root.removeAttribute('data-script');
      try { localStorage.setItem('tp-script', choice); } catch (err) { /* private mode */ }
      showScript();
    });
  });
  if (scriptButtons.length) showScript();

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
  var places = {}; // how far down a long read was when it was closed, by the sheet's id
  // A page shown inside another page (a frame: a viewer, a preview, an embed) leaves the
  // history alone. The page around it may take the Back step for itself, and then a sheet
  // that closes by going back would never close: its Close button, Escape and a tap
  // outside it would all do nothing. There a sheet simply closes. A page of its own keeps
  // the history, so the phone's Back button closes a sheet.
  var ownsHistory = (function () {
    try { return window.top === window.self; } catch (err) { return false; }
  }());
  // Going back in the history must not move the page; where it stands is ours to keep.
  if (ownsHistory) {
    try { history.scrollRestoration = 'manual'; } catch (err) { /* ignore */ }
  }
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
    sheet.classList.remove('is-closing');
    sheet.classList.add('is-open');
    sheet.style.zIndex = String(40 + open.length);
    document.body.classList.add('has-sheet');
    open.push({ el: sheet, opener: opener || null, y: window.pageYOffset });
    if (ownsHistory) {
      try { history.pushState({ tpSheets: open.length, tpVisit: visit }, ''); } catch (err) { /* ignore */ }
    }

    var body = sheet.querySelector('.sheet-body');
    // A long read (data-keep-place) opens again where the reader left it; any other sheet at its top.
    if (body) body.scrollTop = (sheet.hasAttribute('data-keep-place') && places[sheet.id]) || 0;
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
    var body = item.el.querySelector('.sheet-body');
    if (body && item.el.hasAttribute('data-keep-place')) places[item.el.id] = body.scrollTop;
    item.el.classList.remove('is-open');
    item.el.removeAttribute('role');
    item.el.removeAttribute('aria-modal');
    var panel = item.el.querySelector('.sheet-panel');
    slideAway(item.el, panel);
    if (panel) panel.style.transform = '';
    var below = topSheet();
    if (below) below.el.inert = false;
    else {
      if (app) app.inert = false;
      document.body.classList.remove('has-sheet');
    }
    settle(item, !below);
  }

  // A sheet that closes stays on screen while it slides away (.is-closing), from
  // wherever a finger had dragged it to. It is already closed in every other
  // sense: not a dialog, not focusable, and the page behind it is live again.
  function slideAway(sheet, panel) {
    if (!panel || still()) return;
    var dragged = /translateY\(([\d.]+)px\)/.exec(panel.style.transform || '');
    panel.style.setProperty('--from-y', (dragged ? dragged[1] : '0') + 'px');
    sheet.classList.add('is-closing');
    var timer = 0;
    function ended(event) { if (event.target === panel) done(); }
    function done() {
      window.clearTimeout(timer);
      panel.removeEventListener('animationend', ended);
      panel.style.removeProperty('--from-y');
      sheet.classList.remove('is-closing');
    }
    panel.addEventListener('animationend', ended);
    timer = window.setTimeout(done, 400);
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
  // closes a sheet too. Should the Back step not come back to this page (a
  // browser or an extension that takes it), the sheet closes all the same a
  // moment later: a Close button that does nothing is never the answer.
  function sheetsIn(state) {
    return state && state.tpVisit === visit ? state.tpSheets || 0 : 0;
  }
  function closeSheet() {
    if (!open.length) return;
    if (ownsHistory && sheetsIn(history.state) === open.length) {
      var top = topSheet();
      history.back();
      window.setTimeout(function () { if (topSheet() === top) hideTop(); }, 350);
    } else hideTop();
  }
  window.addEventListener('popstate', function (event) {
    // In a frame the page around may send one of its own; the sheets are not in the history there.
    if (!ownsHistory) return;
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
  var segments = all('.top .progress-seg'); // the cards' own marks (the quiz has a row of its own)
  var langLinks = all('[data-lang-link]'); // the quick switch and every link in the language menu
  var current = 0;
  var leaving = null; // the card that is fading away: {card, timer}

  // The card that is left fades away where it stood: for a moment it is held at
  // its place on the screen, out of the page's flow, under the new card.
  function leave(card, shift, box) {
    card.style.top = box.top + 'px';
    card.style.left = box.left + 'px';
    card.style.width = box.width + 'px';
    card.style.setProperty('--leave-x', shift + 'px');
    card.inert = true;
    card.classList.add('is-leaving');
    leaving = { card: card, timer: window.setTimeout(endLeaving, 220) };
  }
  function endLeaving() {
    if (!leaving) return;
    window.clearTimeout(leaving.timer);
    var card = leaving.card;
    leaving = null;
    card.classList.remove('is-leaving');
    card.style.top = card.style.left = card.style.width = '';
    card.style.removeProperty('--leave-x');
    card.inert = false;
    rest(card);
  }
  // Take away whatever a finger's drag left on a card.
  function rest(card) {
    var body = card && card.querySelector('.card-body');
    if (!body) return;
    body.style.transform = body.style.opacity = body.style.transition = '';
  }

  function showCard(number, options) {
    if (!cards.length) return;
    number = Math.max(1, Math.min(cards.length, number || 1));
    var changed = number !== current;
    if (changed && current) {
      endLeaving();
      if (still()) {
        rest(cards[current - 1]);
      } else {
        // Read where the old card stands before anything is changed, so the
        // browser works the page out once for this turn, not twice.
        var box = cards[current - 1].getBoundingClientRect();
        // +1: the new card comes in from the right (the next card on a
        // left-to-right page, the one before on a right-to-left page).
        var side = (number > current ? 1 : -1) * (rtl ? -1 : 1);
        var next = cards[number - 1];
        next.style.setProperty('--turn-x', (side * 26) + 'px');
        next.style.setProperty('--turn-y', '0px');
        // The new card waits while the old one fades (0.14 s, --t-leave), so
        // the two are never read through each other.
        next.style.setProperty('--turn-wait', '0.09s');
        leave(cards[current - 1], -side * 22, box);
      }
    }
    current = number;
    root.setAttribute('data-card', String(number));
    segments.forEach(function (segment, index) {
      segment.classList.toggle('is-done', index < number - 1);
      segment.classList.toggle('is-current', index === number - 1);
    });
    langLinks.forEach(function (link) {
      link.setAttribute('href', link.getAttribute('data-lang-link') + '#card-' + number);
    });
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

    // Swipe sideways. Pages turn the way the language reads. While the finger
    // is down the card follows it a little (less still at the first and the
    // last card, where there is nothing to turn to); let go short of a swipe
    // and it settles back.
    var touch = null;
    var dragged = null; // the card whose body is following the finger
    function settleBack() {
      var card = dragged;
      dragged = null;
      var body = card && card.querySelector('.card-body');
      if (!body) return;
      body.style.transition = 'transform 0.22s cubic-bezier(0.2, 0.75, 0.25, 1), opacity 0.22s linear';
      body.style.transform = body.style.opacity = '';
      window.setTimeout(function () { if (dragged !== card) body.style.transition = ''; }, 260);
    }
    cardsHost.addEventListener('touchstart', function (event) {
      if (dragged) settleBack();
      touch = event.touches.length === 1
        ? { x: event.touches[0].clientX, y: event.touches[0].clientY, t: Date.now() }
        : null;
    }, { passive: true });
    cardsHost.addEventListener('touchmove', function (event) {
      if (!touch || event.touches.length !== 1 || still()) return;
      var dx = event.touches[0].clientX - touch.x;
      var dy = event.touches[0].clientY - touch.y;
      if (!dragged) {
        if (Math.abs(dx) < 12 || Math.abs(dx) < Math.abs(dy) * 1.4) return;
        dragged = cards[current - 1];
      }
      var body = dragged.querySelector('.card-body');
      if (!body) return;
      var forward = rtl ? dx > 0 : dx < 0;
      var somewhere = forward ? current < cards.length : current > 1;
      var shift = dx * (somewhere ? 0.45 : 0.12);
      body.style.transition = 'none';
      body.style.transform = 'translate3d(' + shift.toFixed(1) + 'px, 0, 0)';
      body.style.opacity = String(Math.max(0.45, 1 - Math.abs(shift) / 220).toFixed(3));
    }, { passive: true });
    cardsHost.addEventListener('touchend', function (event) {
      if (!touch) return;
      var end = event.changedTouches[0];
      var dx = end.clientX - touch.x;
      var dy = end.clientY - touch.y;
      var quick = Date.now() - touch.t < 700;
      var followed = !!dragged;
      touch = null;
      // A quick flick turns the card, as before; so does a slower drag that
      // has carried the card a good way, which would otherwise spring back.
      var flick = quick && Math.abs(dx) >= 56 && Math.abs(dx) >= Math.abs(dy) * 1.8;
      var carried = followed && Math.abs(dx) >= 110 && Math.abs(dx) >= Math.abs(dy) * 1.8;
      if (flick || carried) {
        var before = current;
        var forward = rtl ? dx > 0 : dx < 0;
        go(forward ? 1 : -1);
        if (current !== before && !still()) { dragged = null; return; } // the card is on its way out as it is
      }
      if (followed) settleBack();
    });
    cardsHost.addEventListener('touchcancel', function () {
      touch = null;
      if (dragged) settleBack();
    });

    // Tap: the leading third of the card goes back, the rest goes on. A tap
    // on a link, a button or a fold-out is left alone, and so is selected text.
    // A mouse click on the card's text is left alone too: on a computer that is
    // a reader starting to select a word (a double click's first click would
    // otherwise turn the card). A click on the open sky round the text turns.
    var pointer = '';
    cardsHost.addEventListener('pointerdown', function (event) { pointer = event.pointerType || ''; }, { passive: true });
    cardsHost.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button) return;
      if (pointer === 'mouse' && event.target.closest('.card-body')) return;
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
    if (ring) window.setTimeout(function () { ring.classList.remove('moonring--fill'); }, 2700);

    // The fonts of the cards not opened yet. A browser fetches a font file
    // only when text that needs it is first drawn, so the verse on a later
    // card would be drawn in a stand-in font and then set again, moving the
    // page, the first time that card is opened. Once the first card has
    // settled, ask quietly for the font files the other cards will use: the
    // same files, no others, a little sooner. The looking is done in idle
    // moments, and nothing is asked for when the device says to save data.
    var net = navigator.connection;
    if (cards.length > 1 && document.fonts && document.fonts.load && document.fonts.forEach &&
        document.createTreeWalker && window.getComputedStyle && !(net && net.saveData)) {
      var unread = cards.filter(function (card, index) { return index !== current - 1; });
      var shipped = null;   // a shipped family's name, and the ranges of letters its files hold
      var wanted = {};      // a font as CSS writes it, and the letters to be set in it
      var chosen = {};      // a list of families and a letter: the family that draws it
      var later = window.requestIdleCallback
        ? function (work) { window.requestIdleCallback(work, { timeout: 2000 }); }
        : function (work) { window.setTimeout(work, 200); };
      var plain = function (family) { return family.replace(/^\s*["']?|["']?\s*$/g, '').toLowerCase(); };
      var readShipped = function () {
        shipped = {};
        document.fonts.forEach(function (face) {
          var list = shipped[plain(face.family)] || (shipped[plain(face.family)] = []);
          String(face.unicodeRange || 'U+0-10FFFF').split(',').forEach(function (part) {
            var match = /U\+([0-9a-f?]+)(?:-([0-9a-f]+))?/i.exec(part);
            if (!match) return;
            var low = parseInt(match[1].replace(/\?/g, '0'), 16);
            var high = match[2] ? parseInt(match[2], 16) : parseInt(match[1].replace(/\?/g, 'F'), 16);
            list.push([low, high]);
          });
        });
      };
      // A letter is drawn with the first family in the list that has a file
      // for it; a family that is not shipped is the device's own (no file).
      var familyFor = function (families, code) {
        var names = families.split(',');
        for (var f = 0; f < names.length; f++) {
          var list = shipped[plain(names[f])];
          if (!list) continue;
          for (var r = 0; r < list.length; r++) {
            if (code >= list[r][0] && code <= list[r][1]) return plain(names[f]);
          }
        }
        return '';
      };
      // A few milliseconds at a time, so a tap never waits for this.
      var clock = window.performance && performance.now ? function () { return performance.now(); } : Date.now;
      var walker = null;
      var warm = function () {
        var started = clock();
        if (!shipped) { readShipped(); later(warm); return; }
        for (;;) {
          if (!walker) {
            var card = unread.shift();
            if (!card) {
              Object.keys(wanted).forEach(function (font) {
                try { document.fonts.load(font, Object.keys(wanted[font]).join('')).catch(function () {}); } catch (err) { /* ignore */ }
              });
              return;
            }
            walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT, null);
          }
          var node = walker.nextNode();
          if (!node) { walker = null; continue; }
          var text = node.nodeValue;
          if (!/\S/.test(text)) continue;
          var style = window.getComputedStyle(node.parentNode);
          var families = style.fontFamily;
          var known = chosen[families] || (chosen[families] = {});
          for (var i = 0; i < text.length; i++) {
            var letter = text.charAt(i);
            var code = text.charCodeAt(i);
            if (code <= 32 || (code >= 0xD800 && code <= 0xDFFF)) continue;
            var family = known[letter];
            if (family === undefined) family = known[letter] = familyFor(families, code);
            if (!family) continue;
            var font = style.fontStyle + ' ' + style.fontWeight + ' 16px "' + family + '"';
            (wanted[font] || (wanted[font] = {}))[letter] = 1;
          }
          if (clock() - started > 4) { later(warm); return; }
        }
      };
      var begin = function () { window.setTimeout(function () { later(warm); }, 1200); };
      if (document.readyState === 'complete') begin();
      else window.addEventListener('load', begin);
    }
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

  // A long sheet by keyboard. A sheet opens with the focus on its Close button,
  // which is outside the part that scrolls, so the keys that scroll a page
  // would do nothing. Here they scroll the open sheet: the arrows by a few
  // lines, Page Up, Page Down and the space bar by a screen, Home and End to
  // its ends. Typing, choosing from a list and pressing a control keep their keys.
  var SCROLLS = { ArrowDown: 1, ArrowUp: 1, PageDown: 1, PageUp: 1, Home: 1, End: 1, ' ': 1 };
  document.addEventListener('keydown', function (event) {
    if (!open.length || !SCROLLS[event.key] || event.defaultPrevented) return;
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    var target = event.target;
    var tag = (target && target.tagName) || '';
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'AUDIO') return;
    if (event.key === ' ' && (tag === 'BUTTON' || tag === 'A' || tag === 'SUMMARY')) return;
    var body = topSheet().el.querySelector('.sheet-body');
    if (!body) return;
    var screenful = Math.max(80, body.clientHeight - 64);
    var step = { ArrowDown: 64, ArrowUp: -64, PageDown: screenful, PageUp: -screenful, ' ': event.shiftKey ? -screenful : screenful }[event.key];
    if (event.key === 'Home') body.scrollTop = 0;
    else if (event.key === 'End') body.scrollTop = body.scrollHeight;
    else body.scrollTop += step;
    event.preventDefault();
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
