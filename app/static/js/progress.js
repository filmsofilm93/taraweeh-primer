/* The progress page (reader/progress.html): full screen, a screen kept awake,
   and the page brought up to date every ten minutes.

   - Full screen: the button is hidden until this script finds the browser can
     do it (an iPhone cannot). A refusal is caught and changes nothing.
   - Kept awake: entering full screen also asks the browser to keep the screen
     on (Wake Lock API), and asks again when the tab comes back; any refusal is
     caught. Leaving full screen lets the screen sleep again.
   - Up to date: without scripts a refresh tag reloads the page every ten
     minutes. That would drop a screen out of full screen, so here the page is
     fetched instead and, when what it shows has changed (data-version), the
     new <main> is put in place of the old. A failed fetch waits for the next
     turn.
   Nothing here moves anything. */
(function () {
  'use strict';
  var d = document;
  var root = d.documentElement;
  var main = d.querySelector('[data-progress]');
  if (!main) return;

  // -- kept awake --------------------------------------------------------------

  var lock = null;
  var wanted = false;

  function keepAwake() {
    wanted = true;
    if (lock || !('wakeLock' in navigator) || d.visibilityState !== 'visible') return;
    try {
      navigator.wakeLock.request('screen').then(function (granted) {
        lock = granted;
        granted.addEventListener('release', function () { lock = null; });
      }).catch(function () {});
    } catch (err) {}
  }

  function letSleep() {
    wanted = false;
    if (!lock) return;
    try { lock.release().catch(function () {}); } catch (err) {}
    lock = null;
  }

  d.addEventListener('visibilitychange', function () {
    if (wanted && d.visibilityState === 'visible') keepAwake();
  });

  // -- full screen -------------------------------------------------------------

  var button = d.querySelector('[data-fullscreen]');
  var label = button && button.querySelector('[data-fullscreen-label]');

  function fullElement() {
    return d.fullscreenElement || d.webkitFullscreenElement || null;
  }

  function canGoFull() {
    if (root.requestFullscreen) return d.fullscreenEnabled !== false;
    if (root.webkitRequestFullscreen) return d.webkitFullscreenEnabled !== false;
    return false;
  }

  function quietly(asked) {
    if (asked && typeof asked.catch === 'function') asked.catch(function () {});
  }

  function enter() {
    try {
      quietly(root.requestFullscreen ? root.requestFullscreen() : root.webkitRequestFullscreen());
    } catch (err) {}
  }

  function leave() {
    try {
      quietly(d.exitFullscreen ? d.exitFullscreen() : d.webkitExitFullscreen && d.webkitExitFullscreen());
    } catch (err) {}
  }

  function showState() {
    var on = !!fullElement();
    if (label) label.textContent = button.getAttribute(on ? 'data-exit' : 'data-enter');
    if (!on) letSleep();
  }

  if (button && canGoFull()) {
    button.hidden = false;
    button.addEventListener('click', function () {
      if (fullElement()) {
        leave();
      } else {
        enter();
        keepAwake();
      }
    });
    d.addEventListener('fullscreenchange', showState);
    d.addEventListener('webkitfullscreenchange', showState);
  }

  // -- up to date ----------------------------------------------------------------

  var seconds = parseInt(main.getAttribute('data-refresh'), 10) || 600;

  function update() {
    if (!window.fetch || !window.DOMParser) {
      if (!fullElement()) location.reload();
      return;
    }
    fetch(location.href, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('status ' + response.status);
        return response.text();
      })
      .then(function (html) {
        var page = new DOMParser().parseFromString(html, 'text/html');
        var fresh = page.querySelector('[data-progress]');
        if (!fresh || fresh.getAttribute('data-version') === main.getAttribute('data-version')) return;
        var placed = d.importNode(fresh, true);
        main.parentNode.replaceChild(placed, main);
        main = placed;
        if (page.title) d.title = page.title;
      })
      .catch(function () {});
  }

  window.setInterval(update, seconds * 1000);
})();
