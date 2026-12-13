/* Listen with meanings (templates/reader/listen.html).

   Plain JavaScript, no library and no build step. Without this file the page
   still shows every verse with its meanings, and each verse links to its
   recording. This script adds:
   - one Play button for the part: each verse's recording in order (the page's
     JSON, #listen-data), the word being recited lit from the Quran Foundation's
     timings (word position, start and end in milliseconds);
   - the lit word kept in view: the page scrolls only when the word leaves the
     visible area, at once for a reader who asked for less motion, and not for
     a few seconds after the reader scrolled by hand;
   - a tap on a word listens from that word; a verse's own link from that verse;
   - Pause and Resume; at the end of the part the next part is offered;
   - "Show sounds", remembered on this phone (localStorage tp-listen-sounds).
   A screen reader hears the button's state, an error and the end of the part,
   never each word. A recording that will not play says so in one short line. */
(function () {
  'use strict';

  var main = document.querySelector('[data-listen]');
  var source = document.getElementById('listen-data');
  if (!main || !source) return;
  var data;
  try { data = JSON.parse(source.textContent); } catch (err) { return; }
  var strings = data.strings || {};

  function all(selector, scope) {
    return Array.prototype.slice.call((scope || document).querySelectorAll(selector));
  }

  // Each verse: its recording, its words' timings, its panel and its word blocks by position.
  var verses = (data.verses || []).map(function (verse, index) {
    var el = main.querySelector('[data-verse="' + index + '"]');
    var words = {};
    if (el && verse.cut) {
      all('[data-p]', el).forEach(function (word) { words[word.getAttribute('data-p')] = word; });
    }
    return {
      audio: verse.audio || '',
      segments: verse.segments || [],
      cut: !!verse.cut,
      el: el,
      words: words
    };
  });
  if (!verses.length) return;

  var root = document.documentElement;
  var header = document.querySelector('.top');
  var bar = main.querySelector('[data-player]');
  var button = main.querySelector('[data-play]');
  var label = main.querySelector('[data-play-label]');
  var status = main.querySelector('[data-status]');
  var offer = main.querySelector('[data-next-offer]');
  var soundsButton = main.querySelector('[data-sounds]');
  if (!bar || !button || !label) return;

  var calm = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function still() { return !!(calm && calm.matches); }

  // -- What needs this script comes out ---------------------------------------

  bar.hidden = false;
  all('[data-js-only]', main).forEach(function (node) { node.hidden = false; });
  main.classList.add('is-listen-ready');

  // The player stays just under the header.
  function place() {
    if (header) main.style.setProperty('--listen-top', header.offsetHeight + 'px');
  }
  place();
  window.addEventListener('resize', place);
  if (header && 'ResizeObserver' in window) new ResizeObserver(place).observe(header);

  // -- Show sounds -------------------------------------------------------------

  if (soundsButton) {
    soundsButton.setAttribute('aria-pressed', root.classList.contains('listen-sounds') ? 'true' : 'false');
    soundsButton.addEventListener('click', function () {
      var on = !root.classList.contains('listen-sounds');
      root.classList.toggle('listen-sounds', on);
      soundsButton.setAttribute('aria-pressed', on ? 'true' : 'false');
      try { localStorage.setItem('tp-listen-sounds', on ? '1' : '0'); } catch (err) { /* private mode */ }
    });
  }

  // -- Playing -----------------------------------------------------------------

  var audio = new Audio();
  audio.preload = 'auto';
  var warm = null;       // the next verse's recording, fetched ahead so it starts without a gap
  var state = 'idle';    // idle, playing, paused or done
  var at = -1;           // the verse playing (or paused)
  var loaded = -1;       // the verse whose recording the player holds
  var pendingSeek = -1;  // where to start once the recording's length is known (ms)
  var lit = null;        // the lit word
  var frame = 0;
  var touched = 0;       // when the reader last scrolled by hand

  function setState(next) {
    state = next;
    var playing = next === 'playing';
    button.classList.toggle('is-playing', playing);
    label.textContent = playing ? strings.pause : (next === 'paused' ? strings.resume : strings.play);
  }
  function say(text) {
    if (status) status.textContent = text || '';
  }

  function keepInView(el) {
    if (Date.now() - touched < 4000) return;
    var box = el.getBoundingClientRect();
    var top = Math.max(0, bar.getBoundingClientRect().bottom) + 8;
    var bottom = (window.innerHeight || root.clientHeight) - 12;
    if (box.top >= top && box.bottom <= bottom) return;
    // Bring it to a little below the player, with room for the words after it.
    var room = Math.max(0, bottom - top - box.height);
    var y = Math.max(0, window.pageYOffset + box.top - top - room * 0.2);
    try {
      window.scrollTo({ top: y, behavior: still() ? 'auto' : 'smooth' });
    } catch (err) {
      window.scrollTo(0, y);
    }
  }
  window.addEventListener('wheel', function () { touched = Date.now(); }, { passive: true });
  window.addEventListener('touchmove', function () { touched = Date.now(); }, { passive: true });
  window.addEventListener('keydown', function (event) {
    if (!/^(PageUp|PageDown|ArrowUp|ArrowDown|Home|End| )$/.test(event.key)) return;
    if (event.target && event.target.closest && event.target.closest('button, a, input, select, textarea, summary')) return;
    touched = Date.now();
  });

  function light(word) {
    if (word === lit) return;
    if (lit) lit.classList.remove('is-lit');
    lit = word;
    if (word) {
      word.classList.add('is-lit');
      keepInView(word);
    }
  }
  function markVerse(index) {
    verses.forEach(function (verse, i) {
      if (verse.el) verse.el.classList.toggle('is-playing', i === index);
    });
  }

  // The word whose time has come: the latest one begun. Between two words the
  // last one stays lit; before the first, none is.
  function wordAt(verse, ms) {
    var best = null;
    for (var i = 0; i < verse.segments.length; i++) {
      var s = verse.segments[i];
      if (s[1] <= ms && (!best || s[1] >= best[1])) best = s;
    }
    return best ? verse.words[String(best[0])] || null : null;
  }
  // Where a word begins: its own start, or the next timed word's when it has none.
  function startOf(verse, position) {
    var best = null;
    verse.segments.forEach(function (s) {
      if (s[0] >= position && (!best || s[0] < best[0])) best = s;
    });
    return best ? best[1] : 0;
  }

  function tick() {
    frame = 0;
    if (state !== 'playing') return;
    var verse = verses[at];
    if (verse && verse.cut && pendingSeek < 0) light(wordAt(verse, audio.currentTime * 1000));
    frame = window.requestAnimationFrame(tick);
  }
  function ticking() {
    if (!frame) frame = window.requestAnimationFrame(tick);
  }

  function seek(ms) {
    try { audio.currentTime = ms / 1000; } catch (err) { /* not ready: loadedmetadata seeks */ }
  }

  function failed() {
    // Play tries the same verse again, from its start.
    loaded = -1;
    pendingSeek = -1;
    light(null);
    setState(at >= 0 ? 'paused' : 'idle');
    say(strings.error);
  }

  function go() {
    var started;
    try { started = audio.play(); } catch (err) { failed(); return; }
    if (started && started.catch) {
      started.catch(function (err) {
        var name = err && err.name;
        if (name === 'AbortError') return; // the recording changed before it began: not a fault
        if (name === 'NotAllowedError') { setState('paused'); return; } // the phone wants a tap first
        failed();
      });
    }
    ticking();
  }

  // The first verse from ``index`` on that has a recording.
  function playable(index) {
    while (index < verses.length && !verses[index].audio) index++;
    return index;
  }

  function playFrom(index, ms) {
    index = playable(index);
    if (index >= verses.length) { finish(); return; }
    at = index;
    say('');
    if (offer) offer.hidden = true;
    markVerse(index);
    light(null);
    var verse = verses[index];
    if (!verse.cut && verse.el) keepInView(verse.el);
    if (loaded !== index) {
      loaded = index;
      pendingSeek = ms || 0;
      audio.src = verse.audio;
    } else {
      pendingSeek = -1;
      seek(ms || 0);
    }
    setState('playing');
    go();
  }

  function finish() {
    at = -1;
    markVerse(-1);
    light(null);
    setState('done');
    say(data.next ? strings.end : strings.end_last);
    if (offer) offer.hidden = false;
  }

  function warmNext() {
    var next = playable(at + 1);
    if (next >= verses.length) return;
    var url = verses[next].audio;
    if (!warm) {
      warm = new Audio();
      warm.preload = 'auto';
      warm.muted = true;
    }
    if (warm.getAttribute('src') === url) return;
    warm.src = url;
    try { warm.load(); } catch (err) { /* only a head start */ }
  }

  audio.addEventListener('loadedmetadata', function () {
    if (pendingSeek > 0) seek(pendingSeek);
    pendingSeek = -1;
  });
  audio.addEventListener('playing', warmNext);
  audio.addEventListener('ended', function () {
    if (state === 'playing') playFrom(at + 1, 0);
  });
  audio.addEventListener('error', function () {
    if (audio.getAttribute('src') && state === 'playing') failed();
  });
  // Paused or played from outside the page (headphones, the lock screen).
  audio.addEventListener('pause', function () {
    if (state === 'playing' && !audio.ended && pendingSeek < 0) setState('paused');
  });
  audio.addEventListener('play', function () {
    if (state === 'paused' && loaded === at) { setState('playing'); ticking(); }
  });

  button.addEventListener('click', function () {
    if (state === 'playing') {
      audio.pause();
      setState('paused');
    } else if (state === 'paused' && at >= 0 && loaded === at) {
      say('');
      setState('playing');
      go();
    } else if (state === 'paused' && at >= 0) {
      playFrom(at, 0);
    } else {
      playFrom(0, 0);
    }
  });

  // A tap on a word listens from it; a verse's link listens from that verse.
  main.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) return;
    var link = target.closest('[data-from-verse]');
    var holder = target.closest('[data-verse]');
    if (!holder) return;
    var index = parseInt(holder.getAttribute('data-verse'), 10);
    var verse = verses[index];
    if (!verse || !verse.audio) return;
    if (link) {
      event.preventDefault();
      playFrom(index, 0);
      return;
    }
    var word = target.closest('.lw[data-p]');
    if (!word || !verse.cut) return;
    if (window.getSelection && String(window.getSelection())) return; // choosing text, not tapping
    playFrom(index, startOf(verse, parseInt(word.getAttribute('data-p'), 10)));
    light(word);
  });
})();
