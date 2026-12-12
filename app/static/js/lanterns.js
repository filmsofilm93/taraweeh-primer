/* The lanterns (reader/_lanterns.html): the plan's nights, lit on this device.

   A night is finished on this device when its Share card comes into view (at
   least half of it, or half the screen when the card is taller than that):
   its number is kept in localStorage, under one key per mosque made from the
   slug on the row (never from the page's address), as a list of night
   numbers. Nothing is sent anywhere.

   Without this script the row stays hidden: nothing can be known. Without
   storage (a private window that refuses it, storage switched off) the row
   still shows, unlit, and says that this browser cannot keep it, rather than
   "0 of 30 read". Every storage call is wrapped, so the page never breaks.

   Plain JavaScript, no library, no build step. */
(function () {
  'use strict';

  var rows = Array.prototype.slice.call(document.querySelectorAll('[data-lanterns]'));
  if (!rows.length) return;

  var PREFIX = 'tp-lanterns:';

  // Can this browser keep anything? Asked once, by writing and removing a mark.
  var canKeep = (function () {
    try {
      var probe = PREFIX + 'probe';
      window.localStorage.setItem(probe, '1');
      window.localStorage.removeItem(probe);
      return true;
    } catch (err) {
      return false;
    }
  })();

  function nightsIn(raw, total) {
    var list;
    try { list = JSON.parse(raw || '[]'); } catch (err) { return []; }
    if (!Array.isArray(list)) return [];
    var seen = {};
    var nights = [];
    list.forEach(function (value) {
      var n = Number(value);
      if (n === Math.floor(n) && n >= 1 && n <= total && !seen[n]) {
        seen[n] = true;
        nights.push(n);
      }
    });
    return nights.sort(function (a, b) { return a - b; });
  }

  function load(key, total) {
    if (!canKeep) return [];
    try { return nightsIn(window.localStorage.getItem(key), total); } catch (err) { return []; }
  }

  function save(key, nights) {
    if (!canKeep) return false;
    try {
      window.localStorage.setItem(key, JSON.stringify(nights));
      return true;
    } catch (err) {
      return false;
    }
  }

  function setUp(row) {
    var slug = row.getAttribute('data-mosque') || '';
    var total = parseInt(row.getAttribute('data-total') || '0', 10);
    if (!slug || !total) return;
    var key = PREFIX + slug;
    var here = parseInt(row.getAttribute('data-night') || '0', 10);
    var lanterns = Array.prototype.slice.call(row.querySelectorAll('[data-lantern]'));
    var countLine = row.querySelector('[data-lanterns-count]');
    var allLine = row.querySelector('[data-lanterns-all]');
    var note = row.querySelector('[data-lanterns-note]');

    function show(nights) {
      var lit = {};
      nights.forEach(function (n) { lit[n] = true; });
      lanterns.forEach(function (lantern) {
        lantern.classList.toggle('is-lit', !!lit[parseInt(lantern.getAttribute('data-lantern'), 10)]);
      });
      var count = nights.length;
      var line;
      if (!canKeep) line = row.getAttribute('data-no-storage');
      else if (count === 0) line = row.getAttribute('data-count-none');
      else if (count === 1) line = row.getAttribute('data-count-one');
      else if (count === 2) line = row.getAttribute('data-count-two');
      else line = (row.getAttribute('data-count-many') || '').replace('{n}', String(count));
      if (countLine) countLine.textContent = line || '';
      if (allLine) allLine.hidden = !(canKeep && count === total);
      if (note) note.hidden = !canKeep;
    }

    show(load(key, total));
    row.hidden = false;

    // Another tab of the same browser lit a lantern: show it here too.
    window.addEventListener('storage', function (event) {
      if (event.key === key) show(load(key, total));
    });

    // The Share card of the night this page shows: reaching it lights that night.
    if (!here || !canKeep || !('IntersectionObserver' in window)) return;
    var card = row.closest ? row.closest('.card--share') : null;
    if (!card) return;
    var mine = null;
    lanterns.forEach(function (lantern) {
      if (parseInt(lantern.getAttribute('data-lantern'), 10) === here) mine = lantern;
    });

    function reached(entry) {
      if (!entry.isIntersecting) return false;
      if (entry.intersectionRatio >= 0.5) return true;
      var screen = entry.rootBounds ? entry.rootBounds.height : window.innerHeight;
      return screen > 0 && entry.intersectionRect.height >= screen * 0.5;
    }

    var watcher = new IntersectionObserver(function (entries) {
      if (!entries.some(reached)) return;
      var nights = load(key, total);
      if (nights.indexOf(here) !== -1) { watcher.disconnect(); return; } // lit on an earlier visit
      nights.push(here);
      nights.sort(function (a, b) { return a - b; });
      if (!save(key, nights)) return;
      if (mine) {
        // The glow plays once; the class goes when it is over, so showing the
        // card again (it is hidden between turns) does not replay it.
        mine.classList.add('is-lighting');
        window.setTimeout(function () { mine.classList.remove('is-lighting'); }, 2000);
      }
      show(nights);
      watcher.disconnect();
    }, { threshold: [0, 0.25, 0.5, 0.75, 1] });
    watcher.observe(card);
  }

  rows.forEach(setUp);
})();
