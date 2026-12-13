/* A plan of one's own (/plan, templates/reader/plan.html).

   The page works without this script: its forms are plain GETs and the whole
   plan is in the address. The script adds three things, all in this browser:

   - It remembers the last plan's address (localStorage tp-plan) and, on /plan
     with nothing asked, offers "Open my plan". Nothing reaches the server.
   - It picks out tonight when the plan has dates: the row whose date is
     today's, counted as the mosque pages count it (the night turns at noon),
     by the phone's own clock. Dates only; no time zones.
   - The language links keep the plan (the shared menu links to /plan alone). */
(function () {
  'use strict';

  var KEY = 'tp-plan';
  var main = document.querySelector('[data-plan="own"]');
  if (!main) return;
  var address = main.getAttribute('data-plan-address') || '';

  function read() {
    try { return localStorage.getItem(KEY) || ''; } catch (err) { return ''; }
  }
  function keep(value) {
    try { localStorage.setItem(KEY, value); } catch (err) { /* private mode: nothing kept */ }
  }
  // Only an address of this page is ever followed.
  function isPlanAddress(value) {
    return /^\/plan\?pace=[a-z0-9]+(?:&[A-Za-z0-9_=:%.-]*)*$/.test(value);
  }

  if (address && isPlanAddress(address)) {
    keep(address);
    // The language menu and the quick switch: the same plan, in another language.
    Array.prototype.forEach.call(document.querySelectorAll('[data-lang-link]'), function (link) {
      var code = /[?&]lang=([a-z]+)/.exec(link.getAttribute('data-lang-link') || '');
      if (!code) return;
      var href = address + '&lang=' + code[1];
      link.setAttribute('href', href);
      link.setAttribute('data-lang-link', href);
    });
  } else {
    var offer = main.querySelector('[data-plan-saved]');
    var saved = read();
    if (offer && saved && isPlanAddress(saved)) {
      offer.querySelector('a').setAttribute('href', saved);
      offer.hidden = false;
    }
  }

  // Tonight, when the nights have dates.
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  var day = new Date(Date.now() - 12 * 60 * 60 * 1000); // the night turns at noon
  var today = day.getFullYear() + '-' + pad(day.getMonth() + 1) + '-' + pad(day.getDate());
  var row = main.querySelector('.plan-night[data-date="' + today + '"]');
  if (!row) return;
  row.classList.add('is-tonight');
  var tag = row.querySelector('[data-tonight-tag]');
  if (tag) tag.hidden = false;
  var box = row.querySelector('.plan-night-box');
  if (box) box.open = true;
  var jump = main.querySelector('[data-plan-jump]');
  var label = jump && jump.querySelector('[data-plan-jump-label]');
  var name = row.querySelector('.plan-night-label');
  if (jump && label && name) {
    label.textContent = (label.getAttribute('data-template') || '{night}').replace('{night}', name.textContent);
    jump.querySelector('a').setAttribute('href', '#' + row.id);
    jump.hidden = false;
  }
})();
