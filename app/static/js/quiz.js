/* The quiz a night's last card opens: one question at a time.

   Plain JavaScript, no library and no build step. The page works without this
   file: the sheet then lists every question with its answer, its explanation
   and the cited verse inside a fold-out. This script turns that list into a
   self-test:

   - one question on show, under a "Question 2 of 4" line;
   - the three options become real buttons, in the stored order;
   - on a choice the options lock, the chosen one and the right one are marked
     with an icon and words (the page's own <template> elements), the
     explanation is said through a live region, and the cited verse appears
     under it on its paper panel, exactly as the page drew it;
   - then "Next question"; after the last, a small row of stars (one a
     question, lit where the answer matched), the number in words, the same
     kind line whatever it is, "Try again" and "Close";
   - marks over the question show how far along the reader is, like the marks
     over the cards.

   Until the reader has chosen, the answer, the explanation and the verse are
   not in the page at all: this script holds them aside. (They are in the page's
   source, as they must be for the version without scripts. This is a self-test,
   not an examination.)

   Nothing is sent anywhere. How far the reader has got is kept in
   sessionStorage, which lasts only as long as this tab, so the sheet reopens
   where it was left. Opening and closing the sheet, and focus going back to the
   card, are story.js's work; this file never touches them.

   Nothing here animates. Two classes name the moments the stylesheet may
   move something (extras.css, and only for a reader who has not asked for
   reduced motion): "is-arriving" on a question or the end the reader has just
   stepped to, "is-fresh" on a question just answered. Each is taken away
   again after a second, so a sheet that is merely opened again stays still. */
(function () {
  'use strict';

  var quiz = document.querySelector('[data-quiz]');
  if (!quiz) return;

  var sheet = quiz.closest('.sheet');
  var body = sheet ? sheet.querySelector('.sheet-body') : null;
  var result = quiz.querySelector('[data-quiz-result]');
  var scoreHeading = quiz.querySelector('[data-quiz-score]');
  var scoreCount = quiz.querySelector('[data-quiz-score-count]');
  var again = quiz.querySelector('[data-quiz-again]');
  var steps = quiz.querySelectorAll('.quiz-progress .progress-seg');
  var stars = quiz.querySelectorAll('[data-quiz-star]');
  var storeKey = 'tp-quiz-' + (quiz.getAttribute('data-quiz-key') || '');
  if (!result || !scoreHeading || !scoreCount) return;

  function all(selector, scope) {
    return Array.prototype.slice.call(scope.querySelectorAll(selector));
  }

  // The marks for a locked option: "Your answer", "The right answer", or both.
  var marks = {};
  all('template[data-quiz-mark]', quiz).forEach(function (template) {
    marks[template.getAttribute('data-quiz-mark')] = template;
  });
  function markFor(kind) {
    var template = marks[kind];
    if (!template) return null;
    var source = template.content || template;
    var first = source.firstElementChild;
    return first ? first.cloneNode(true) : null;
  }

  // -- Each question, taken apart once -----------------------------------------

  var questions = all('[data-quiz-item]', quiz).map(function (item, index) {
    var fold = item.querySelector('details.quiz-answer');
    var q = {
      item: item,
      answer: parseInt(item.getAttribute('data-answer'), 10),
      heading: item.querySelector('.quiz-question'),
      right: item.querySelector('[data-quiz-right]'),
      explain: item.querySelector('[data-quiz-explain]'),
      after: item.querySelector('[data-quiz-after]'),
      said: document.createElement('div'),
      verdict: document.createElement('p'),
      buttons: []
    };

    // The options become buttons. Their text is moved, not copied.
    q.buttons = all('[data-quiz-option]', item).map(function (choice) {
      var button = document.createElement('button');
      var number = parseInt(choice.getAttribute('data-quiz-option'), 10);
      button.type = 'button';
      button.className = 'quiz-option';
      while (choice.firstChild) button.appendChild(choice.firstChild);
      choice.appendChild(button);
      button.addEventListener('click', function () { choose(index, number); });
      return button;
    });

    // Where the verdict is said. It is in the page, empty, before the reader
    // chooses, so that a screen reader announces what is then put into it.
    q.said.className = 'quiz-said';
    q.said.setAttribute('role', 'status');
    q.said.setAttribute('aria-live', 'polite');
    q.verdict.className = 'quiz-verdict';
    item.insertBefore(q.said, fold);

    // The answer, the explanation and the verse leave the page until then.
    [q.right, q.explain, q.after].forEach(function (part) {
      if (part && part.parentNode) part.parentNode.removeChild(part);
    });
    if (fold) item.removeChild(fold);
    item.removeAttribute('data-answer');

    var step = q.after ? q.after.querySelector('.quiz-step') : null;
    var next = q.after ? q.after.querySelector('[data-quiz-next]') : null;
    if (step) step.hidden = false;
    if (next) next.addEventListener('click', function () { go(index + 1); });
    return q;
  });
  if (!questions.length) return;

  // -- Where the reader is ---------------------------------------------------------

  var chosen = questions.map(function () { return 0; });  // the option taken for each question; 0 for none yet
  var at = 0;  // the question on show, from 0; questions.length is the closing panel

  function save() {
    try {
      sessionStorage.setItem(storeKey, JSON.stringify({ chosen: chosen, at: at }));
    } catch (err) { /* private mode: the page still remembers until it is left */ }
  }
  function restore() {
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(storeKey) || 'null'); } catch (err) { saved = null; }
    if (!saved || !Array.isArray(saved.chosen) || saved.chosen.length !== questions.length) return;
    // Answers count only as far as they run without a gap.
    for (var i = 0; i < questions.length; i++) {
      var value = saved.chosen[i];
      if (value !== 1 && value !== 2 && value !== 3) break;
      chosen[i] = value;
    }
    var reached = chosen.indexOf(0) === -1 ? questions.length : chosen.indexOf(0);
    var wanted = typeof saved.at === 'number' ? Math.floor(saved.at) : 0;
    at = Math.max(0, Math.min(wanted, reached));
  }

  // A moment the stylesheet may answer with a little movement: named, then forgotten.
  var moments = [];
  function moment(node, name) {
    node.classList.add(name);
    moments.push(window.setTimeout(function () { node.classList.remove(name); }, 1100));
  }
  function forget() {
    moments.forEach(function (timer) { window.clearTimeout(timer); });
    moments = [];
    questions.forEach(function (q) { q.item.classList.remove('is-arriving', 'is-fresh'); });
    result.classList.remove('is-arriving');
  }

  // -- Drawing ------------------------------------------------------------------------

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  // One question as it stands: open, or answered and locked.
  function draw(index) {
    var q = questions[index];
    var value = chosen[index];
    q.item.classList.toggle('is-answered', !!value);
    q.buttons.forEach(function (button, i) {
      var number = i + 1;
      var old = button.querySelector('.quiz-mark');
      if (old) button.removeChild(old);
      button.classList.toggle('is-chosen', !!value && number === value);
      button.classList.toggle('is-right', !!value && number === q.answer);
      if (!value) { button.removeAttribute('aria-disabled'); return; }
      // Locked, but still reachable: a reader can go back over the three options.
      button.setAttribute('aria-disabled', 'true');
      var kind = number === q.answer ? (number === value ? 'chosen-right' : 'right') : (number === value ? 'chosen' : '');
      var mark = kind ? markFor(kind) : null;
      if (mark) button.appendChild(mark);
    });

    clear(q.said);
    if (value) {
      q.verdict.textContent = quiz.getAttribute(value === q.answer ? 'data-right' : 'data-wrong') || '';
      q.said.appendChild(q.verdict);
      if (value !== q.answer && q.right) q.said.appendChild(q.right);
      if (q.explain) q.said.appendChild(q.explain);
      if (q.after) q.item.appendChild(q.after);
    } else if (q.after && q.after.parentNode) {
      q.after.parentNode.removeChild(q.after);
    }
  }

  // Show the question the reader is on, or the closing panel.
  function show(moveFocus) {
    var done = at >= questions.length;
    forget();
    questions.forEach(function (q, index) { q.item.hidden = index !== at; });
    result.hidden = !done;
    // The marks over the question: those behind the reader, and the one they are on.
    Array.prototype.forEach.call(steps, function (step, index) {
      step.classList.toggle('is-done', done || index < at);
      step.classList.toggle('is-current', !done && index === at);
    });
    if (done) {
      var matched = 0;
      chosen.forEach(function (value, index) {
        var right = value === questions[index].answer;
        if (right) matched += 1;
        if (stars[index]) stars[index].classList.toggle('is-lit', right);
      });
      scoreCount.textContent = (quiz.getAttribute('data-score') || '{n} / {total}')
        .replace('{n}', String(matched)).replace('{total}', String(questions.length));
    }
    if (body) body.scrollTop = 0;
    if (moveFocus) {
      // The reader has just stepped here (not merely opened the sheet again).
      moment(done ? result : questions[at].item, 'is-arriving');
      (done ? scoreHeading : questions[at].heading).focus({ preventScroll: true });
    }
    save();
  }

  // -- What the reader does ----------------------------------------------------------

  function choose(index, number) {
    if (index !== at || chosen[index]) return;  // one choice a question
    chosen[index] = number;
    forget();
    draw(index);
    moment(questions[index].item, 'is-fresh');
    save();
    bringIntoView(questions[index], number);
  }

  // After a choice: scroll the sheet so the reader sees how it went. What must
  // stay in view are the two marked options, the chosen one (which keeps the
  // focus) and the right one; the verdict and the top of the verse come into
  // view as far as that allows. On a small screen with large text the three
  // options can be taller than the sheet: then the top of the higher marked
  // option may slide under the sheet's head, but never its mark.
  function bringIntoView(q, number) {
    if (!body) return;
    var frame = body.getBoundingClientRect();
    var chosenButton = q.buttons[number - 1];
    var rightButton = q.buttons[q.answer - 1] || chosenButton;
    var higher = number <= q.answer ? chosenButton : rightButton;
    var lower = number <= q.answer ? rightButton : chosenButton;
    var mark = higher.querySelector('.quiz-mark') || higher;
    var keepWhole = higher.getBoundingClientRect().top - frame.top - 8;
    var keepMark = mark.getBoundingClientRect().top - frame.top - 8;
    var forVerdict = q.said.getBoundingClientRect().bottom + 72 - frame.bottom;
    var forLower = lower.getBoundingClientRect().bottom + 8 - frame.bottom;
    var move;
    if (keepWhole < 0) {
      // The reader had scrolled down past the higher one: come back up to it,
      // as far as the lower one stays in view.
      move = Math.max(keepWhole, Math.min(0, forLower));
    } else {
      move = Math.max(0, Math.min(forVerdict, keepWhole));
      if (forLower > move) move = Math.max(move, Math.min(forLower, keepMark));
    }
    if (move) body.scrollTop += move;
  }

  function go(index) {
    at = Math.max(0, Math.min(index, questions.length));
    show(true);
  }

  if (again) {
    again.addEventListener('click', function () {
      chosen = questions.map(function () { return 0; });
      questions.forEach(function (q, index) { draw(index); });
      go(0);
    });
  }

  // -- Start ---------------------------------------------------------------------------

  restore();
  quiz.classList.add('is-live');
  questions.forEach(function (q, index) { draw(index); });
  show(false);
})();
