/* The Recite page: Tilawa (tilawa.dev) listens while the reader recites.

   Plain JavaScript, no build step. Tilawa itself is one ES module
   (static/vendor/tilawa/, made as its README says), loaded with import() when
   the page opens; the listening model it needs (25 MB on a phone, 68 MB
   elsewhere), its Quran reference and the ONNX Runtime come from tilawa.dev the
   first time and are kept by the browser after that. The voice never leaves
   the phone: Tilawa runs here, and the only thing this page ever sends to the
   server is a pair of verse keys, when the reader asks for questions.

   Revise: the reader picks a stretch of tonight's verses (one surah, one
   quarter) and a way, then Begin. Tilawa follows a declared passage
   (startMemorization). Each word it hears is marked as heard; "From memory"
   hides every word until then. A possible slip is marked lightly while Tilawa
   waits for the next word; once it is sure (confirmed) the word is marked as
   missed, said differently or added, by a sign and by words for a screen
   reader, never by colour alone; a slip the reader corrects is taken away.
   Stop ends the session and lists what was recited and the slips.

   Find a verse: free recitation. When Tilawa is sure where the reader is, the
   page stops listening and shows that verse as the server draws it (stored
   Arabic and the named translation, on a paper panel).

   Questions: the verses recited (or found) go to the server, which writes
   questions on them guided by Qaf (pipeline/recital_quiz.py), then the page
   asks how it is going until they are ready, and shows them in the night
   quiz's own markup, run by quiz.js. */
(function () {
  'use strict';

  var root = document.querySelector('[data-recite]');
  if (!root) return;
  var stringsNode = document.getElementById('recite-strings');
  var S = {};
  try { S = JSON.parse(stringsNode ? stringsNode.textContent : '{}'); } catch (err) { S = {}; }

  function tr(key, values) {
    var text = S[key] || key;
    Object.keys(values || {}).forEach(function (name) { text = text.split('{' + name + '}').join(String(values[name])); });
    return text;
  }
  function one(selector, scope) { return (scope || root).querySelector(selector); }
  function all(selector, scope) { return Array.prototype.slice.call((scope || root).querySelectorAll(selector)); }

  var tabs = one('[data-tabs]');
  var panels = { revise: one('[data-panel="revise"]'), find: one('[data-panel="find"]') };
  var live = one('[data-live]');
  var status = one('[data-status]');
  var meterBar = one('[data-meter-bar]');
  var text = one('[data-text]');
  var result = one('[data-result]');
  var found = one('[data-found]');
  var questions = one('[data-questions]');
  var questionsStatus = one('[data-questions-status]');
  var questionsBody = one('[data-questions-body]');
  if (!panels.revise || !live || !text) return;

  all('[data-js-only]').forEach(function (node) { node.hidden = false; });
  if (tabs) tabs.hidden = false;

  var tab = 'revise';
  var busy = false;
  var current = null; // { session, mic, prepared, kind }
  var lastRange = null; // [from, to] of the last recitation or verse found

  // -- Tilawa, loaded once ----------------------------------------------------------

  var module = null;
  var modulePromise = null;
  var tilawaPromise = null;
  var progressHook = null;

  function loadModule() {
    if (!modulePromise) {
      modulePromise = import(root.getAttribute('data-tilawa')).then(function (m) { module = m; return m; });
      modulePromise.catch(function () { modulePromise = null; });
    }
    return modulePromise;
  }
  function loadTilawa() {
    if (!tilawaPromise) {
      tilawaPromise = loadModule().then(function (m) {
        return m.createTilawa({ onProgress: function (p) { if (progressHook) progressHook(p); } });
      });
      tilawaPromise.catch(function () { tilawaPromise = null; });
    }
    return tilawaPromise;
  }
  // The script is fetched while the reader chooses; the model only on Begin.
  if ('requestIdleCallback' in window) window.requestIdleCallback(function () { loadModule().catch(function () {}); });
  else setTimeout(function () { loadModule().catch(function () {}); }, 800);

  // iOS Safari starts audio only inside the tap itself, before anything is awaited.
  function prepareMicrophone() {
    if (module && module.prepareMicrophone) {
      try { return module.prepareMicrophone(); } catch (err) { return null; }
    }
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return null;
    var context = new Ctx();
    if (context.resume) context.resume().catch(function () {});
    var stream = navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false }
    });
    stream.catch(function () {});
    var released = false;
    return {
      context: context,
      stream: stream,
      release: function () {
        if (released) return;
        released = true;
        stream.then(function (s) { s.getTracks().forEach(function (t) { t.stop(); }); }, function () {});
        if (context.close) context.close().catch(function () {});
      }
    };
  }

  // -- What the page shows ----------------------------------------------------------

  function say(line) { if (status) status.textContent = line; }
  function chosen(name) {
    var input = one('input[name="' + name + '"]:checked');
    return input || null;
  }
  function stretchPaper(number) { return one('[data-stretch="' + number + '"]'); }

  function showStretch() {
    var input = chosen('stretch');
    var number = input ? input.value : '1';
    all('[data-stretch]').forEach(function (paper) { paper.hidden = paper.getAttribute('data-stretch') !== number; });
  }
  function showMode() {
    var mode = chosen('mode');
    root.classList.toggle('is-memory', !!mode && mode.value === 'memory' && tab === 'revise');
  }
  function setTab(name) {
    if (busy) return;
    tab = name;
    all('[data-tab]').forEach(function (button) { button.setAttribute('aria-pressed', String(button.getAttribute('data-tab') === name)); });
    panels.revise.hidden = name !== 'revise';
    if (panels.find) panels.find.hidden = name !== 'find';
    text.hidden = name !== 'revise';
    if (result) result.hidden = true;
    if (found) found.hidden = true;
    if (questions) questions.hidden = true;
    showMode();
  }
  all('[data-tab]').forEach(function (button) {
    button.addEventListener('click', function () { setTab(button.getAttribute('data-tab')); });
  });
  all('input[name="stretch"]').forEach(function (input) { input.addEventListener('change', function () { clearMarks(); showStretch(); }); });
  all('input[name="mode"]').forEach(function (input) { input.addEventListener('change', showMode); });
  showStretch();
  showMode();
  if (location.hash === '#find' && panels.find) setTab('find');

  function lock(on) {
    busy = on;
    all('input[name="stretch"], input[name="mode"], [data-tab], [data-begin], [data-find]').forEach(function (node) { node.disabled = on; });
    live.hidden = !on;
    root.classList.toggle('is-listening', on);
  }

  // -- Words: heard, current, slips -------------------------------------------------

  var slips = {}; // checker id -> { cls, word }

  function wordAt(ref) {
    if (!ref) return null;
    var verse = one('.rv[data-surah="' + ref.surah + '"][data-ayah="' + ref.ayah + '"]', text);
    if (!verse) return null;
    var count = parseInt(verse.getAttribute('data-words'), 10) || 0;
    // Tilawa's reference splits one verse (37:130) into one word more than the stored text.
    var n = Math.max(1, Math.min(ref.word || 1, count || 1));
    return one('.rw[data-w="' + n + '"]', verse);
  }
  function wordsBetween(start, end) {
    var a = wordAt(start), b = wordAt(end);
    if (!a || !b) return a ? [a] : [];
    var words = all('.rw', text);
    var i = words.indexOf(a), j = words.indexOf(b);
    if (i < 0 || j < 0) return [a];
    if (j < i) { var k = i; i = j; j = k; }
    return words.slice(i, j + 1);
  }
  function clearMarks() {
    all('.rw', text).forEach(function (word) {
      word.className = 'rw';
      var label = word.querySelector('.rw-label');
      if (label) label.remove();
    });
    slips = {};
  }

  var lastScroll = 0;
  function keepInView(word) {
    var now = Date.now();
    if (!word || now - lastScroll < 900) return;
    var box = word.getBoundingClientRect();
    var high = window.innerHeight * 0.25, low = window.innerHeight * 0.75;
    if (box.top < high || box.bottom > low) {
      lastScroll = now;
      var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      word.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' });
    }
  }

  var CLASSES = {
    wrong_word: 'is-wrong', omitted_word: 'is-missed', added_word: 'is-added', skipped_passage: 'is-skipped'
  };

  function markSlip(event) {
    var word = wordAt(event.location);
    var old = slips[event.id];
    if (old && old.word) {
      old.word.classList.remove('is-suspect', old.cls);
      var oldLabel = old.word.querySelector('.rw-label[data-id="' + event.id + '"]');
      if (oldLabel) oldLabel.remove();
    }
    if (event.state === 'resolved' || event.state === 'uncertain' || !word) { delete slips[event.id]; return; }
    var cls = CLASSES[event.errorClass] || 'is-wrong';
    if (event.state === 'suspected') {
      word.classList.add('is-suspect');
      slips[event.id] = { cls: 'is-suspect', word: word };
      return;
    }
    // confirmed
    word.classList.add(cls, 'is-shown');
    var label = document.createElement('span');
    label.className = 'visually-hidden rw-label';
    label.setAttribute('data-id', event.id);
    label.setAttribute('lang', root.getAttribute('data-lang'));
    label.textContent = ' (' + tr('recite_mark_' + event.errorClass) + ')';
    word.appendChild(label);
    slips[event.id] = { cls: cls, word: word, event: event };
  }

  function onRevise(event) {
    if (event.type === 'position') {
      if (event.state === 'locked' && event.observed && event.observed[0]) {
        var best = event.observed[0];
        wordsBetween(best.span && best.span.start, best.word).forEach(function (w) { w.classList.add('is-heard'); });
        all('.rw.is-current', text).forEach(function (w) { w.classList.remove('is-current'); });
        var word = wordAt(best.word);
        if (word) { word.classList.add('is-heard', 'is-current'); keepInView(word); }
        say(tr('recite_following', { ref: best.word.surah + ':' + best.word.ayah }));
      } else if (event.state === 'lost') {
        say(tr('recite_lost'));
      }
    } else if (event.type === 'checker') {
      markSlip(event);
    }
  }

  // -- Listening ------------------------------------------------------------------------

  function micProblem(err) {
    var reason = err && err.reason;
    if (reason === 'denied') return tr('recite_mic_denied');
    if (reason === 'insecure-context') return tr('recite_mic_insecure');
    if (reason === 'unavailable') return tr('recite_mic_unavailable');
    return '';
  }
  function loadProblem(err) {
    var name = err && (err.name || (err.constructor && err.constructor.name)) || '';
    if (/MicrophoneError/.test(name) || (err && err.reason)) return micProblem(err) || tr('recite_mic_unavailable');
    if (/TilawaLoad|Integrity|Budget|AbortError|TypeError/.test(name)) return tr('recite_load_error');
    return tr('recite_unsupported');
  }

  function start(kind) {
    if (busy) return;
    var prepared = prepareMicrophone();
    if (result) result.hidden = true;
    if (found) found.hidden = true;
    if (questions) questions.hidden = true;
    lock(true);
    say(tr('recite_preparing'));
    progressHook = function (p) {
      if (p && !p.fromCache && p.total) say(tr('recite_loading', { percent: Math.round((p.fraction || 0) * 100) }));
    };
    var events = [];
    var stretch = chosen('stretch');
    loadTilawa().then(function (tilawa) {
      progressHook = null;
      var session;
      if (kind === 'revise') {
        clearMarks();
        showStretch();
        session = tilawa.startMemorization(
          {
            surah: parseInt(stretch.getAttribute('data-surah'), 10),
            fromAyah: parseInt(stretch.getAttribute('data-from'), 10),
            toAyah: parseInt(stretch.getAttribute('data-to'), 10)
          },
          { confirm: { after: 'next-word' } }
        );
      } else {
        session = tilawa.startFreeRecitation();
      }
      current = { session: session, prepared: prepared, kind: kind, mic: null, events: events };
      session.subscribe(function (event) {
        events.push(event);
        if (kind === 'revise') onRevise(event);
        else onFind(event);
      });
      say(tr(kind === 'revise' ? 'recite_listening' : 'recite_find_searching'));
      return tilawa.listen(session, {
        prepared: prepared || undefined,
        onLevel: function (db) {
          if (!meterBar) return;
          var level = Math.max(0, Math.min(1, (db + 60) / 50));
          meterBar.style.transform = 'scaleX(' + level.toFixed(3) + ')';
        }
      }).then(function (mic) {
        if (!current || current.session !== session) { mic.stop(); return; }
        current.mic = mic;
      });
    }).catch(function (err) {
      progressHook = null;
      if (prepared) prepared.release();
      current = null;
      lock(false);
      live.hidden = false;
      say(loadProblem(err));
      if (window.console) console.warn('Recite: could not start', err);
    });
  }

  function stop() {
    var run = current;
    current = null;
    if (!run) { lock(false); return Promise.resolve(); }
    var ending = run.mic ? run.mic.stop() : (run.session.end ? run.session.end() : Promise.resolve([]));
    return Promise.resolve(ending).catch(function () {}).then(function () {
      if (run.prepared && !run.mic) run.prepared.release();
      var mistakes = [];
      try { mistakes = run.session.mistakes(); } catch (err) { mistakes = []; }
      var recited = module && module.ayahsRecited ? module.ayahsRecited(run.events || []) : [];
      try { run.session.dispose(); } catch (err) { /* already gone */ }
      lock(false);
      if (meterBar) meterBar.style.transform = 'scaleX(0)';
      if (run.kind === 'revise') showResult(recited, mistakes);
    });
  }

  function showResult(recited, mistakes) {
    if (!result) return;
    var stretch = chosen('stretch');
    var surah = parseInt(stretch.getAttribute('data-surah'), 10);
    var ayahs = recited.filter(function (r) { return r.surah === surah; }).map(function (r) { return r.ayah; });
    var line = one('[data-result-line]', result);
    var slipsLine = one('[data-slips-line]', result);
    var list = one('[data-slips]', result);
    var ask = one('[data-ask]', result);
    list.innerHTML = '';
    if (!ayahs.length) {
      line.textContent = tr('recite_done_nothing');
      slipsLine.textContent = '';
      ask.hidden = true;
      if (one('.recite-ask-sub', result)) one('.recite-ask-sub', result).hidden = true;
      lastRange = null;
    } else {
      var low = Math.min.apply(null, ayahs), high = Math.max.apply(null, ayahs);
      lastRange = [surah + ':' + low, surah + ':' + high];
      line.textContent = tr('recite_done_recited', { start: lastRange[0], end: lastRange[1] });
      ask.hidden = false;
      if (one('.recite-ask-sub', result)) one('.recite-ask-sub', result).hidden = false;
      var n = mistakes.length;
      slipsLine.textContent = n === 0 ? tr('recite_slips_none')
        : n === 1 ? tr('recite_slips_one') : n === 2 ? tr('recite_slips_two') : tr('recite_slips_many', { n: n });
      mistakes.forEach(function (m) {
        var item = document.createElement('li');
        var words = document.createElement('span');
        words.textContent = tr('recite_slip_' + m.errorClass, {
          ref: m.location.surah + ':' + m.location.ayah, n: m.location.word
        });
        item.appendChild(words);
        var word = wordAt(m.location);
        if (word) {
          var show = document.createElement('button');
          show.type = 'button';
          show.className = 'quiet-button recite-show';
          show.textContent = tr('recite_show');
          show.addEventListener('click', function () {
            word.classList.add('is-shown');
            word.scrollIntoView({ block: 'center' });
            word.classList.remove('is-flash');
            void word.offsetWidth;
            word.classList.add('is-flash');
          });
          item.appendChild(show);
        }
        list.appendChild(item);
      });
    }
    result.hidden = false;
    result.focus();
  }

  // -- Find a verse -------------------------------------------------------------------

  var sure = { key: '', count: 0 };
  function onFind(event) {
    if (event.type !== 'position' || event.state !== 'locked' || !event.observed || !event.observed[0]) return;
    var w = event.observed[0].word;
    var key = w.surah + ':' + w.ayah;
    sure = sure.key === key ? { key: key, count: sure.count + 1 } : { key: key, count: 1 };
    if (sure.count >= 3 || event.observed[0].confidence >= 0.9) {
      var foundKey = key;
      sure = { key: '', count: 0 };
      stop().then(function () { showFound(foundKey); });
    }
  }

  function showFound(key) {
    var url = root.getAttribute('data-verse-url') + '?key=' + encodeURIComponent(key) + '&lang=' + encodeURIComponent(root.getAttribute('data-lang'));
    fetch(url, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error('verse ' + r.status);
      return r.json();
    }).then(function (body) {
      one('[data-found-verse]', found).innerHTML = body.html;
      lastRange = [body.key, body.key];
      var ask = one('[data-ask-found]', found);
      if (ask) ask.hidden = !body.night;
      found.hidden = false;
      found.focus();
    }).catch(function () {
      live.hidden = false;
      say(tr('recite_load_error'));
    });
  }

  // -- Questions ----------------------------------------------------------------------

  var polling = null;
  var quizRuns = 0;

  function questionsSay(line) { if (questionsStatus) questionsStatus.textContent = line; }

  function showQuestions(html) {
    questionsSay('');
    questionsBody.innerHTML = html;
    var old = document.querySelector('script[data-recite-quiz]');
    if (old) old.remove();
    var script = document.createElement('script');
    script.src = root.getAttribute('data-quiz-js') + '?run=' + (++quizRuns);
    script.setAttribute('data-recite-quiz', '');
    document.body.appendChild(script);
  }

  function follow(body) {
    if (polling) { clearTimeout(polling); polling = null; }
    if (body.status === 'ready' && body.html) { showQuestions(body.html); return; }
    if (body.status === 'none') { questionsSay(tr('recite_questions_none')); return; }
    if (body.status === 'failed') { questionsSay(tr('recite_questions_failed')); return; }
    if (body.status === 'refused') {
      questionsSay(tr(body.reason === 'cap' ? 'recite_questions_cap'
        : body.reason === 'not_set_up' ? 'recite_questions_not_set_up' : 'recite_questions_failed'));
      return;
    }
    questionsSay(tr('recite_questions_writing'));
    if (body.poll) {
      polling = setTimeout(function () {
        fetch(body.poll, { credentials: 'same-origin' })
          .then(function (r) { return r.json(); })
          .then(follow)
          .catch(function () { questionsSay(tr('recite_questions_failed')); });
      }, 3000);
    }
  }

  function askQuestions() {
    if (!lastRange || !questions) return;
    questions.hidden = false;
    questionsBody.innerHTML = '';
    questionsSay(tr('recite_questions_writing'));
    questions.focus();
    var form = new FormData();
    form.append('from', lastRange[0]);
    form.append('to', lastRange[1]);
    form.append('lang', root.getAttribute('data-lang'));
    fetch(root.getAttribute('data-questions-url'), {
      method: 'POST',
      body: form,
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': root.getAttribute('data-csrf') }
    }).then(function (r) {
      return r.json().catch(function () { return { status: 'failed' }; });
    }).then(follow).catch(function () { questionsSay(tr('recite_questions_failed')); });
  }

  // -- Buttons ----------------------------------------------------------------------------

  var begin = one('[data-begin]');
  if (begin) begin.addEventListener('click', function () { start('revise'); });
  var listen = one('[data-find]');
  if (listen) listen.addEventListener('click', function () { start('find'); });
  var stopButton = one('[data-stop]');
  if (stopButton) stopButton.addEventListener('click', function () { stop(); });
  var again = one('[data-again]');
  if (again) again.addEventListener('click', function () { result.hidden = true; if (questions) questions.hidden = true; start('revise'); });
  var findAgain = one('[data-find-again]');
  if (findAgain) findAgain.addEventListener('click', function () { found.hidden = true; if (questions) questions.hidden = true; start('find'); });
  var ask = one('[data-ask]');
  if (ask) ask.addEventListener('click', askQuestions);
  var askFound = one('[data-ask-found]');
  if (askFound) askFound.addEventListener('click', askQuestions);

  // Leaving the page stops the microphone.
  window.addEventListener('pagehide', function () { if (current) stop(); });
})();
