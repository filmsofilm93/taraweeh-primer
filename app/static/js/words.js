/* The Words page (templates/reader/words.html): the "I know this word" marks,
   playing one word's recording, and "Find a word you heard".

   Nothing here leaves the phone except the word recordings it plays and, when
   the reader asks to search the whole Quran, the list of the Quran's words
   (/words/find.json) from this app. The marks are kept in localStorage
   (tp-known-words), on this phone only. */
(function () {
  'use strict';

  var page = document.querySelector('[data-words]');
  if (!page) return;
  var lang = page.getAttribute('data-lang') || 'en';
  var total = parseInt(page.getAttribute('data-total'), 10) || 0;

  function all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }
  function fill(template, values) {
    return String(template).replace(/\{(\w+)\}/g, function (m, name) {
      return Object.prototype.hasOwnProperty.call(values, name) ? values[name] : m;
    });
  }
  all('[data-js-only]').forEach(function (el) { el.hidden = false; });

  /* -- Words the reader knows ---------------------------------------------- */

  var KEY = page.getAttribute('data-known-key') || 'tp-known-words';
  var known = {};
  var canStore = true;
  try {
    (JSON.parse(localStorage.getItem(KEY) || '[]') || []).forEach(function (rank) { known[String(rank)] = true; });
  } catch (err) { canStore = false; }

  var line = page.querySelector('[data-known-line]');
  var lineText = page.querySelector('[data-known-text]');
  var bar = page.querySelector('[data-known-bar]');

  function updateKnown() {
    var count = 0;
    var heard = 0;
    all('.ww-common-item').forEach(function (item) {
      var rank = item.getAttribute('data-rank');
      var isKnown = !!known[rank];
      item.classList.toggle('is-known', isKnown);
      var box = item.querySelector('[data-known]');
      if (box) box.checked = isKnown;
      if (isKnown) {
        count += 1;
        heard += parseInt(item.getAttribute('data-count'), 10) || 0;
      }
    });
    if (!line) return;
    var percent = total ? Math.round(100 * heard / total) : 0;
    lineText.textContent = count
      ? fill(lineText.getAttribute('data-some'), { known: count, percent: percent + '%' })
      : lineText.getAttribute('data-none');
    if (bar) bar.style.width = Math.min(100, percent) + '%';
  }

  if (line && canStore) {
    line.hidden = false;
    all('[data-known]').forEach(function (box) {
      box.addEventListener('change', function () {
        if (box.checked) known[box.value] = true; else delete known[box.value];
        try { localStorage.setItem(KEY, JSON.stringify(Object.keys(known).map(Number))); } catch (err) {}
        updateKnown();
      });
    });
    updateKnown();
  } else {
    all('.ww-known-toggle').forEach(function (el) { el.hidden = true; });
  }

  /* -- One word's recording ------------------------------------------------- */

  var audio = null;
  var playing = null;
  function stop() {
    if (playing) playing.classList.remove('is-playing');
    playing = null;
  }
  document.addEventListener('click', function (event) {
    var link = event.target.closest && event.target.closest('[data-word-audio]');
    if (!link) return;
    event.preventDefault();
    if (!audio) {
      audio = new Audio();
      audio.addEventListener('ended', stop);
      audio.addEventListener('error', stop);
    }
    if (playing === link && !audio.paused) { audio.pause(); stop(); return; }
    stop();
    playing = link;
    link.classList.add('is-playing');
    audio.src = link.getAttribute('href');
    var started = audio.play();
    if (started && started.catch) started.catch(stop);
  });

  /* -- Find a word you heard ------------------------------------------------- */

  var form = page.querySelector('[data-find]');
  var input = page.querySelector('[data-find-input]');
  var results = page.querySelector('[data-find-results]');
  if (!form || !input || !results) return;
  form.hidden = false;

  var here = [];
  try { here = JSON.parse(document.getElementById('words-find').textContent) || []; } catch (err) {}
  // An entry: [sound, letters, written, meaning, meaning's language, times here, first place, times in the Quran]
  var quran = null; // the whole Quran's entries, once fetched
  var asked = false;

  var MARKS = /[ؐ-ًؚ-ٰٟۖ-ۭ࣓-ࣿـ]/g;

  /* Latin letters as they are heard: the marks, joins and doubled letters that a
     listener cannot hear or will not type are taken away, and sounds an English
     or Urdu speaker writes in more than one way are written one way. */
  function latin(text) {
    var s = String(text || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
    s = s.replace(/[ʿʾ‘’'`ʼ]/g, '');
    s = s.replace(/[^a-z]/g, '');
    s = s.replace(/kh/g, 'k').replace(/gh/g, 'g').replace(/sh/g, 'S')
         .replace(/dh/g, 'z').replace(/th/g, 's').replace(/q/g, 'k').replace(/c/g, 'k')
         .replace(/ee/g, 'i').replace(/oo/g, 'u').replace(/ou/g, 'u').replace(/e/g, 'i').replace(/o/g, 'u')
         .replace(/ai/g, 'ay').replace(/au/g, 'aw');
    return s.replace(/(.)\1+/g, '$1');
  }
  /* Arabic letters without marks, with the letters that are written in more than one way joined. */
  function arabic(text) {
    return String(text || '').replace(MARKS, '')
      .replace(/[آأإٱٲٳ]/g, 'ا')
      .replace(/ى/g, 'ي').replace(/ة/g, 'ه')
      .replace(/ؤ/g, 'و').replace(/ئ/g, 'ي')
      .replace(/[^ء-ي]/g, '');
  }
  /* The same word without "the" in front, or without its ending vowel. */
  function latinForms(s) {
    var out = [s];
    var core = s.replace(/^(wa|fa|bi|li|ka)?(a?l)(?=[a-z])/, '');
    if (core && core !== s) out.push(core);
    out.slice().forEach(function (x) {
      var cut = x.replace(/(un|in|an|u|i|a|h)$/, '');
      if (cut.length >= 2 && cut !== x) out.push(cut);
      // A word ending in -ah or -at (jannah, jannatun) is one word, heard either way.
      var tied = x.replace(/a(h|t|tun|tin|tan|tu|ti|ta)$/, 'a');
      if (tied.length >= 2 && tied !== x && out.indexOf(tied) < 0) out.push(tied);
    });
    return out;
  }
  function arabicForms(s) {
    var out = [s];
    var core = s.replace(/^(و|ف|ب|ل|ك)?ال/, '');
    if (core && core !== s) out.push(core);
    return out;
  }
  function distance(a, b) {
    if (a === b) return 0;
    var prev = [], cur = [], i, j;
    for (j = 0; j <= b.length; j++) prev[j] = j;
    for (i = 1; i <= a.length; i++) {
      cur = [i];
      for (j = 1; j <= b.length; j++) {
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a.charAt(i - 1) === b.charAt(j - 1) ? 0 : 1));
      }
      prev = cur;
    }
    return prev[b.length];
  }
  function prepare(list) {
    return list.map(function (e) {
      return { e: e, latin: latinForms(latin(e[0])), arabic: arabicForms(arabic(e[1] || e[2])) };
    });
  }
  var herePrepared = prepare(here);
  var quranPrepared = null;

  /* How far a word is from what was typed: 0 is the same. A form with "the" or
     the ending vowel taken off counts a little further than the whole word, and
     a word that begins with what was typed is a near miss. */
  function score(item, forms, isArabic) {
    var best = 99;
    var mine = isArabic ? item.arabic : item.latin;
    forms.forEach(function (q, qi) {
      mine.forEach(function (m, mi) {
        var d = distance(q, m);
        if (q.length >= 3 && m.length > q.length && m.indexOf(q) === 0) {
          d = Math.min(d, 0.5 + (m.length - q.length) * 0.3);
        }
        d += (qi ? 0.25 : 0) + (mi ? 0.25 : 0);
        if (d < best) best = d;
      });
    });
    return best;
  }
  function allowance(length) {
    return length <= 3 ? 0.5 : length <= 5 ? 1.25 : length <= 8 ? 1.75 : 2.5;
  }
  function search(list, query, skip) {
    var isArabic = /[\u0600-\u06ff]/.test(query);
    var q = isArabic ? arabic(query) : latin(query);
    if (q.length < 2) return [];
    var forms = isArabic ? arabicForms(q) : latinForms(q);
    var allowed = allowance(q.length);
    var found = [];
    list.forEach(function (item) {
      if (skip && skip[item.e[0]]) return;
      var s = score(item, forms, isArabic);
      if (s <= allowed) found.push({ item: item, score: s });
    });
    found.sort(function (a, b) { return a.score - b.score || b.item.e[5] - a.item.e[5]; });
    return found.slice(0, 8).map(function (f) { return f.item.e; });
  }

  function wordAudio(loc) {
    var p = String(loc).split(':');
    function pad(n) { return ('00' + n).slice(-3); }
    return 'https://audio.qurancdn.com/wbw/' + pad(p[0]) + '_' + pad(p[1]) + '_' + pad(p[2]) + '.mp3';
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function row(e, inRange) {
    var li = el('li', 'paper ww-found');
    var ar = el('span', 'ww-ar ww-hafs', e[2] || e[1]);
    ar.setAttribute('lang', 'ar'); ar.setAttribute('dir', 'rtl'); ar.setAttribute('translate', 'no');
    li.appendChild(ar);
    var text = el('span', 'ww-found-text');
    var top = el('span');
    var sound = el('span', 'ww-sound', e[0]);
    sound.setAttribute('lang', 'ar-Latn'); sound.setAttribute('dir', 'ltr'); sound.setAttribute('translate', 'no');
    top.appendChild(sound);
    if (e[3]) {
      top.appendChild(el('span', 'dot', ' · '));
      var mean = el('span', 'ww-mean', e[3]);
      mean.setAttribute('lang', e[4]); mean.setAttribute('dir', e[4] === 'ur' ? 'rtl' : 'ltr');
      top.appendChild(mean);
      if (e[4] !== lang) top.appendChild(el('span', 'ww-mean-label', ' ' + results.getAttribute('data-meaning-en')));
    }
    text.appendChild(top);
    var counts = inRange
      ? fill(results.getAttribute('data-times-tonight'), { n: e[5] }) + ' · ' + fill(results.getAttribute('data-times-quran'), { n: e[7] })
      : fill(results.getAttribute('data-times-quran'), { n: e[7] });
    var sub = el('span', 'ww-found-sub', counts + ' · ' + fill(results.getAttribute('data-first'), { ref: e[6].split(':').slice(0, 2).join(':') }));
    text.appendChild(sub);
    li.appendChild(text);
    var hear = el('a', 'ww-hear');
    hear.href = wordAudio(e[6]);
    hear.setAttribute('data-word-audio', '');
    hear.setAttribute('aria-label', results.getAttribute('data-hear') + ': ' + e[0]);
    hear.innerHTML = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>';
    li.appendChild(hear);
    return li;
  }
  function group(title, list, inRange) {
    var box = document.createDocumentFragment();
    box.appendChild(el('p', 'ww-find-group', title));
    var ol = el('ul', 'ww-find-list');
    list.forEach(function (e) { ol.appendChild(row(e, inRange)); });
    box.appendChild(ol);
    return box;
  }

  function render() {
    var query = input.value.trim();
    results.textContent = '';
    if (!query) return;
    var inHere = search(herePrepared, query, null);
    if (inHere.length) results.appendChild(group(results.getAttribute('data-tonight'), inHere, true));
    if (quranPrepared) {
      var skip = {};
      here.forEach(function (e) { skip[e[0]] = true; });
      var more = search(quranPrepared, query, skip);
      if (more.length) results.appendChild(group(results.getAttribute('data-quran'), more, false));
      if (!inHere.length && !more.length) results.appendChild(el('p', 'ww-find-note', results.getAttribute('data-none-quran')));
      return;
    }
    if (!inHere.length) results.appendChild(el('p', 'ww-find-note', results.getAttribute('data-none')));
    var wrap = el('p', 'ww-find-more');
    var button = el('button', 'quiet-button', results.getAttribute('data-more'));
    button.type = 'button';
    button.addEventListener('click', loadQuran);
    wrap.appendChild(button);
    results.appendChild(wrap);
  }

  function loadQuran() {
    if (asked) return;
    asked = true;
    results.appendChild(el('p', 'ww-find-note', results.getAttribute('data-loading')));
    fetch(page.getAttribute('data-find-url'), { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then(function (list) { quran = list; quranPrepared = prepare(list); render(); })
      .catch(function () {
        asked = false;
        render();
        results.appendChild(el('p', 'ww-find-note', results.getAttribute('data-failed')));
      });
  }

  var timer = null;
  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(render, 160);
  });
  form.addEventListener('submit', function (event) {
    event.preventDefault();
    render();
  });
})();
